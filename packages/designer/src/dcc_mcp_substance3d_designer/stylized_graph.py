"""Small typed builder over the Designer SD API for procedural texture graphs.

Used by the designer-stylized skill scripts. Import only inside Designer.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Iterable, Optional, Sequence

BLEND_COPY = 0
BLEND_ADD = 1
BLEND_SUBTRACT = 2
BLEND_MULTIPLY = 3
BLEND_DIVIDE = 8


class GraphBuilder:
    """Create a compositing graph of a fixed size and wire nodes by output id."""

    def __init__(self, identifier: str, width: int, height: int, *, bits16: bool = False) -> None:
        import sd
        from sd.api.sbs.sdsbscompgraph import SDSBSCompGraph
        from sd.api.sdapplication import SDApplicationPath
        from sd.api.sdbasetypes import int2
        from sd.api.sdproperty import SDPropertyCategory, SDPropertyInheritanceMethod
        from sd.api.sdvalueint2 import SDValueInt2
        from sd.ui.graphgrid import GraphGrid

        self.application = sd.getContext().getSDApplication()
        self.packages = self.application.getPackageMgr()
        self.resources = Path(self.application.getPath(SDApplicationPath.DefaultResourcesDir)) / "packages"
        self.package = self.packages.newUserPackage()
        self.graph = SDSBSCompGraph.sNew(self.package)
        self.graph.setIdentifier(identifier)
        # A new graph's $outputsize is relative to its parent; make it absolute first.
        size = self.graph.getPropertyFromId("$outputsize", SDPropertyCategory.Input)
        self.graph.setPropertyInheritanceMethod(size, SDPropertyInheritanceMethod.Absolute)
        self.graph.setInputPropertyValueFromId(
            "$outputsize", SDValueInt2.sNew(int2(int(math.log2(width)), int(math.log2(height))))
        )
        if bits16:
            fmt = self.graph.getPropertyFromId("$format", SDPropertyCategory.Input)
            if fmt is not None:
                self.graph.setPropertyInheritanceMethod(fmt, SDPropertyInheritanceMethod.Absolute)
                self._set(self.graph, "$format", 1)  # 16 bits per channel
        self.grid = GraphGrid.sGetFirstLevelSize()
        self.outputs: dict = {}

    # -- values ---------------------------------------------------------------
    def _enumerators(self, prop_type) -> list:
        out = []
        for item in prop_type.getEnumerators():
            default = item.getDefaultValue() if hasattr(item, "getDefaultValue") else None
            out.append((item.getId(), int(default.get()) if default is not None else len(out)))
        return out

    def _set(self, node, prop_id: str, value) -> None:
        from sd.api.apiexception import APIException
        from sd.api.sdbasetypes import ColorRGBA, float4
        from sd.api.sdproperty import SDPropertyCategory
        from sd.api.sdvaluebool import SDValueBool
        from sd.api.sdvaluecolorrgba import SDValueColorRGBA
        from sd.api.sdvalueenum import SDValueEnum
        from sd.api.sdvaluefloat import SDValueFloat
        from sd.api.sdvaluefloat4 import SDValueFloat4
        from sd.api.sdvalueint import SDValueInt

        prop = node.getPropertyFromId(prop_id, SDPropertyCategory.Input)
        if prop is None:
            raise LookupError(f"node has no input {prop_id}")
        prop_type = prop.getType()
        kind = type(prop_type).__name__
        if kind == "SDTypeEnum":
            choices = self._enumerators(prop_type)
            for ident, number in choices:
                if (isinstance(value, str) and ident == value) or (not isinstance(value, str) and number == int(value)):
                    try:
                        new = SDValueEnum.sFromValueId(prop_type.getId(), ident)
                    except APIException:
                        # Enums declared in a library package are not registered globally;
                        # their inputs take the enumerator's integer value.
                        new = SDValueInt.sNew(number)
                    break
            else:
                raise LookupError(f"{prop_id}: no enumerator {value!r} in {choices}")
        elif kind == "SDTypeInt":
            new = SDValueInt.sNew(int(value))
        elif kind == "SDTypeBool":
            new = SDValueBool.sNew(bool(value))
        elif kind == "SDTypeFloat":
            new = SDValueFloat.sNew(float(value))
        elif kind == "SDTypeFloat4":
            values = tuple(float(v) for v in (value if isinstance(value, (list, tuple)) else (value,) * 4))
            new = SDValueFloat4.sNew(float4(*values))
        elif kind == "SDTypeColorRGBA":
            rgba = tuple(float(v) for v in value) + ((1.0,) if len(value) == 3 else ())
            new = SDValueColorRGBA.sNew(ColorRGBA(*rgba))
        else:
            raise TypeError(f"{prop_id} has unsupported type {kind} ({prop_type.getId()})")
        node.setInputPropertyValueFromId(prop_id, new)

    def set(self, node, **values) -> None:
        for prop_id, value in values.items():
            self._set(node, prop_id, value)

    # -- nodes ----------------------------------------------------------------
    def _place(self, node, column: float, row: float):
        from sd.api.sdbasetypes import float2

        node.setPosition(float2(column * self.grid * 1.5, row * self.grid * 1.5))
        return node

    def library(self, name: str, column: float = 0, row: float = 0):
        loaded = self.packages.loadUserPackage(str(self.resources / f"{name}.sbs"), True)
        resource = loaded.findResourceFromUrl(name) if loaded is not None else None
        if resource is None:
            raise LookupError(f"Designer library resource {name} is unavailable")
        return self._place(self.graph.newInstanceNode(resource), column, row)

    def atomic(self, kind: str, column: float = 0, row: float = 0):
        node = self.graph.newNode(f"sbs::compositing::{kind}")
        if node is None:
            raise LookupError(f"Designer atomic node {kind} is unavailable")
        return self._place(node, column, row)

    @staticmethod
    def first_output(node) -> str:
        from sd.api.sdproperty import SDPropertyCategory

        return node.getProperties(SDPropertyCategory.Output)[0].getId()

    def connect(self, src, dst, dst_input: str) -> None:
        src.newPropertyConnectionFromId(self.first_output(src), dst, dst_input)

    def quarter_turn(self, node) -> None:
        """Rotate a linear gradient by 90 degrees so it varies along x."""
        from sd.api.sdproperty import SDPropertyCategory

        prop_type = node.getPropertyFromId("rotation", SDPropertyCategory.Input).getType()
        kind = type(prop_type).__name__
        if kind == "SDTypeEnum":
            ident = next((i for i, _n in self._enumerators(prop_type) if "90" in i), None)
            if ident is None:
                raise LookupError("no 90-degree rotation")
            self._set(node, "rotation", ident)
        else:
            self._set(node, "rotation", 1 if kind == "SDTypeInt" else 0.25)

    def gradient_map(self, src, keys: Sequence, column: float = 0, row: float = 0):
        """keys: (position, (r, g, b)) colour keys, or (position, v) grey keys (returns grey)."""
        from sd.api.sdbasetypes import ColorRGBA
        from sd.api.sdtypestruct import SDTypeStruct
        from sd.api.sdvaluearray import SDValueArray
        from sd.api.sdvaluecolorrgba import SDValueColorRGBA
        from sd.api.sdvaluefloat import SDValueFloat
        from sd.api.sdvaluestruct import SDValueStruct

        grey = all(not isinstance(v, (list, tuple)) for _p, v in keys)
        node = self.atomic("gradient", column, row)
        key_type = SDTypeStruct.sNew("sbs::compositing::gradient_key_rgba")
        array = SDValueArray.sNew(key_type, 0)
        last = -1.0
        for position, value in keys:
            position = float(position)
            if position <= last + 1e-5:
                continue
            last = position
            rgb = (float(value),) * 3 if grey else tuple(float(c) for c in value)
            key = SDValueStruct.sNew(key_type)
            key.setPropertyValueFromId("value", SDValueColorRGBA.sNew(ColorRGBA(*rgb, 1.0)))
            key.setPropertyValueFromId("position", SDValueFloat.sNew(position))
            key.setPropertyValueFromId("midpoint", SDValueFloat.sNew(0.5))
            array.pushBack(key)
        node.setInputPropertyValueFromId("gradientrgba", array)
        self.connect(src, node, "input1")
        return self.grayscale(node, column + 0.5, row) if grey else node

    def curve(self, src, function, samples: int = 33, column: float = 0, row: float = 0):
        """Grey gradient map sampling function(x) for x in 0..1."""
        keys = [(i / (samples - 1), min(max(function(i / (samples - 1)), 0.0), 1.0)) for i in range(samples)]
        return self.gradient_map(src, keys, column, row)

    def grayscale(self, src, column: float = 0, row: float = 0, weights: Optional[Iterable[float]] = None):
        node = self.atomic("grayscaleconversion", column, row)
        self.connect(src, node, "input1")
        if weights is not None:
            self._set(node, "channelsweights", tuple(weights))
        return node

    def uniform(self, rgb, column: float = 0, row: float = 0):
        node = self.atomic("uniform", column, row)
        self._set(node, "outputcolor", tuple(rgb))
        return node

    def blend(self, source, destination, mode: int, *, opacity=None, amount: float = 1.0, column=0, row=0):
        node = self.atomic("blend", column, row)
        self.connect(source, node, "source")
        self.connect(destination, node, "destination")
        if opacity is not None:
            self.connect(opacity, node, "opacity")
        self._set(node, "blendingmode", mode)
        self._set(node, "opacitymult", amount)
        return node

    def levels(self, src, *, in_low=0.0, in_high=1.0, out_low=0.0, out_high=1.0, column=0, row=0):
        node = self.atomic("levels", column, row)
        self.connect(src, node, "input1")
        for prop_id, value in (
            ("levelinlow", in_low),
            ("levelinhigh", in_high),
            ("leveloutlow", out_low),
            ("levelouthigh", out_high),
        ):
            from sd.api.sdproperty import SDPropertyCategory

            kind = type(node.getPropertyFromId(prop_id, SDPropertyCategory.Input).getType()).__name__
            self._set(node, prop_id, (value,) * 4 if kind == "SDTypeFloat4" else value)
        return node

    def normal(self, src, intensity: float, *, opengl: bool = True, column=0, row=0):
        node = self.atomic("normal", column, row)
        self.connect(src, node, "input1")
        self._set(node, "intensity", intensity)
        # Designer's normal node writes DirectX (green down) unless inversedy is set.
        self._set(node, "inversedy", opengl)
        return node

    # -- outputs --------------------------------------------------------------
    def output(self, name: str, source, usage: str, channels: str = "RGBA", color_space: str = "sRGB") -> None:
        from sd.api.sdtypeusage import SDTypeUsage
        from sd.api.sdvaluearray import SDValueArray
        from sd.api.sdvalueusage import SDUsage, SDValueUsage

        node = self._place(self.graph.newNode("sbs::compositing::output"), 20, len(self.outputs) * 2)
        usages = SDValueArray.sNew(SDTypeUsage.sNew(), 0)
        usages.pushBack(SDValueUsage.sNew(SDUsage.sNew(usage, channels, color_space)))
        node.setAnnotationPropertyValueFromId("usages", usages)
        self.connect(source, node, "inputNodeOutput")
        self.outputs[name] = source

    def compute_and_save(self, package_file: Path, texture_dir: Path, prefix: str) -> dict:
        from sd.api.sdproperty import SDPropertyCategory

        self.graph.compute()
        if not self.packages.savePackageAs(self.package, str(package_file)) and not package_file.is_file():
            raise RuntimeError("Designer package was not saved")
        files = {}
        for name, source in self.outputs.items():
            value = source.getPropertyValueFromId(self.first_output(source), SDPropertyCategory.Output)
            if value is None:
                raise RuntimeError(f"Designer output {name} did not compute")
            path = texture_dir / f"{prefix}{name}.png"
            value.get().save(str(path))
            if not path.is_file():
                raise RuntimeError(f"Designer map {name} was not written")
            files[name] = str(path)
        return files
