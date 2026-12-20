"""Generate a draft `jnpr.get` module (frozen dataclasses 1:1 with Junos XML) from one outputs file.

Usage:
    generate_fact_class.py outputs/chassis/fpc.md [-o fpc.py] [--rules scripts/generate_fact_class.yaml]

Workflow: generate -> review the .py file (manually or with an LLM) -> adjust it -> adjust rules for next runs.

Inference from all `## <command> | display xml` sections of the file:
- element with child elements -> class; element with text only -> field
- element repeated under one parent (or listed in rules `repeated`) -> list, or dict if items have a unique key
- field type: int / float if all sample values parse as such, else str; empty marker element -> bool
- XML attributes -> extra fields: `<temperature celsius="0">` -> `temperature_celsius`
- every field is optional (`| None = None`, empty list / dict), except dict keys
"""

from __future__ import annotations

import keyword
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import click
import yaml
from lxml import etree

DEFAULT_RULES = Path(__file__).with_suffix(".yaml")
SECTION = re.compile(r"^## (?P<cmd>.+?) \| display xml\s*$", re.MULTILINE)
INT = re.compile(r"^-?\d+$")
FLOAT = re.compile(r"^-?\d+\.\d+$")


@dataclass
class Rules:
    keys: list[str] = field(default_factory=list)
    repeated: list[str] = field(default_factory=list)
    ignore_elements: list[str] = field(default_factory=list)
    ignore_attributes: list[str] = field(default_factory=list)
    types: dict[str, str] = field(default_factory=dict)

    @classmethod
    def load(cls, path: Path) -> Rules:
        data: dict[str, Any] = yaml.safe_load(path.read_text()) or {}
        return cls(**{name: data.get(name) or default for name, default in vars(cls()).items()})


@dataclass
class ChildStat:
    max_count: int = 0
    present: int = 0  # number of parent instances containing the child
    keys: list[str] | None = None  # key candidates valid in all parent instances


@dataclass
class Node:
    tag: str
    instances: int = 0
    container: bool = False
    children: dict[str, ChildStat] = field(default_factory=dict)
    attrs: dict[str, list[str]] = field(default_factory=dict)
    texts: list[str] = field(default_factory=list)


def parse_sections(text: str) -> list[tuple[str, str]]:
    """(command, xml) for each `## <command> | display xml` section; code fences are optional."""
    matches = list(SECTION.finditer(text))
    if not matches:
        return []
    ends = [match.start() for match in matches[1:]] + [len(text)]
    sections = []
    for match, end in zip(matches, ends, strict=True):
        body = text[match.end() : end]
        xml = "\n".join(line for line in body.strip().splitlines() if not line.startswith("```"))
        sections.append((match["cmd"].strip(), xml))
    return sections


def to_xml(xml: str) -> etree._Element:
    """Parse like `lxml_cmd`: namespaces removed by text replacement."""
    output = xml.replace(" xmlns=", " xmlnamespace=").replace("junos:", "")
    parser = etree.XMLParser(resolve_entities=False)
    return etree.fromstring(output.encode(), parser)  # local sample files


class Schema:
    def __init__(self, rules: Rules) -> None:
        self.rules = rules
        self.nodes: dict[str, Node] = {}
        self.roots: list[str] = []

    def add(self, reply: etree._Element) -> None:
        for element in reply:
            if not isinstance(element.tag, str) or element.tag in self.rules.ignore_elements:
                continue
            if element.tag not in self.roots:
                self.roots.append(element.tag)
            self.visit(element)

    def visit(self, element: etree._Element) -> None:
        tag = str(element.tag)
        node = self.nodes.setdefault(tag, Node(tag))
        node.instances += 1
        for name, value in element.attrib.items():
            if name not in self.rules.ignore_attributes:
                node.attrs.setdefault(str(name), []).append(str(value).strip())
        children: dict[str, list[etree._Element]] = {}
        for child in element:
            if isinstance(child.tag, str):
                children.setdefault(child.tag, []).append(child)
        if children:
            node.container = True
        else:
            node.texts.append((element.text or "").strip())
        for child_tag, items in children.items():
            stat = node.children.setdefault(child_tag, ChildStat())
            stat.max_count = max(stat.max_count, len(items))
            stat.present += 1
            keys = [key for key in self.rules.keys if self.unique_key(items, key)]
            stat.keys = keys if stat.keys is None else [key for key in stat.keys if key in keys]
            for item in items:
                self.visit(item)

    @staticmethod
    def unique_key(items: list[etree._Element], key: str) -> bool:
        values = [item.findtext(key) for item in items]
        return all(value is not None for value in values) and len(set(values)) == len(values)

    def repeated(self, parent: Node, tag: str) -> bool:
        return parent.children[tag].max_count > 1 or tag in self.rules.repeated

    def dict_key(self, parent: Node, tag: str) -> str | None:
        """Key child of `tag` items under `parent`, if they become a dict."""
        keys = parent.children[tag].keys
        return keys[0] if keys and self.repeated(parent, tag) else None

    def key_of(self, tag: str) -> str | None:
        """Key child of `tag`, if `tag` items become a dict under any parent."""
        for parent in self.nodes.values():
            if tag in parent.children and (key := self.dict_key(parent, tag)):
                return key
        return None

    def leaf_type(self, name: str, values: list[str]) -> str:
        if name in self.rules.types:
            return self.rules.types[name]
        values = [value for value in values if value]
        if not values:
            return "bool"
        if all(INT.match(value) for value in values):
            return "int"
        if all(INT.match(value) or FLOAT.match(value) for value in values):
            return "float"
        return "str"


def class_name(tag: str) -> str:
    return "".join(part.capitalize() for part in re.split(r"[^0-9a-zA-Z]+", tag) if part)


def field_name(name: str) -> str:
    result = re.sub(r"[^0-9a-zA-Z_]", "_", name)
    return f"{result}_" if keyword.iskeyword(result) or result in {"cls", "xml", "dataclasses"} else result


def convert(type_: str, var: str) -> str:
    return var if type_ == "str" else f"{type_}({var})"


class Generator:
    def __init__(self, schema: Schema) -> None:
        self.schema = schema
        self.classes: dict[str, str] = {}

    def generate_class(self, tag: str, constants: list[str] | None = None, base: str = "") -> None:
        if class_name(tag) in self.classes:
            return
        self.classes[class_name(tag)] = ""  # reserve, children are generated first
        node = self.schema.nodes[tag]
        required: list[tuple[str, str, str]] = []  # (name, annotation, code)
        optional: list[tuple[str, str, str]] = []

        for attr, values in node.attrs.items():
            type_ = self.schema.leaf_type(f"{tag}@{attr}", values)
            type_ = "str" if type_ == "bool" else type_
            code = f"{convert(type_, 'v')} if (v := xml.get({attr!r})) is not None else None"
            optional.append((field_name(attr), f"{type_} | None = None", code))

        for child_tag in node.children:
            child = self.schema.nodes[child_tag]
            name = field_name(child_tag)
            repeated = self.schema.repeated(node, child_tag)
            if child.container:
                self.generate_class(child_tag)
                cls = class_name(child_tag)
                if dict_key := self.schema.dict_key(node, child_tag):
                    key = field_name(dict_key)
                    key_type = self.schema.leaf_type(dict_key, self.schema.nodes[dict_key].texts)
                    code = f"{{item.{key}: item for item in ({cls}.from_xml(e) for e in xml.findall({child_tag!r}))}}"
                    ann = f"dict[{key_type}, {cls}] = dataclasses.field(default_factory=dict)"
                    optional.append((name, ann, code))
                elif repeated:
                    code = f"[{cls}.from_xml(e) for e in xml.findall({child_tag!r})]"
                    optional.append((name, f"list[{cls}] = dataclasses.field(default_factory=list)", code))
                else:
                    code = f"{cls}.from_xml(e) if (e := xml.find({child_tag!r})) is not None else None"
                    optional.append((name, f"{cls} | None = None", code))
                continue

            type_ = self.schema.leaf_type(child_tag, child.texts)
            if child_tag == self.schema.key_of(tag):
                text = f"xml.findtext({child_tag!r}, default='')"
                required.append((name, type_, f"{text}.strip()" if type_ == "str" else convert(type_, text)))
            elif type_ == "bool":
                optional.append((name, "bool = False", f"xml.find({child_tag!r}) is not None"))
            elif repeated:
                value = "v.strip()" if type_ == "str" else convert(type_, "v")
                code = f"[{value} for e in xml.findall({child_tag!r}) if (v := e.text) is not None]"
                optional.append((name, f"list[{type_}] = dataclasses.field(default_factory=list)", code))
            else:
                value = "v.strip()" if type_ == "str" else convert(type_, "v")
                code = f"{value} if (v := xml.findtext({child_tag!r})) is not None else None"
                optional.append((name, f"{type_} | None = None", code))
            for attr, values in child.attrs.items():
                attr_type = self.schema.leaf_type(f"{child_tag}@{attr}", values)
                attr_type = "str" if attr_type == "bool" else attr_type
                code = (
                    f"{convert(attr_type, 'v')} if (e := xml.find({child_tag!r})) is not None "
                    f"and (v := e.get({attr!r})) is not None else None"
                )
                optional.append((field_name(f"{child_tag}_{attr}"), f"{attr_type} | None = None", code))

        fields = required + optional
        lines = ["@dataclass(frozen=True)", f"class {class_name(tag)}{f'({base})' if base else ''}:"]
        lines += [f"    {constant}" for constant in constants or []] + ([""] if constants and fields else [])
        lines += [f"    {name}: {annotation}" for name, annotation, _ in fields]
        lines += [] if fields or constants else ["    pass"]
        lines += [
            "",
            "    @classmethod",
            "    def from_xml(cls, xml: etree._Element) -> Self:",
            "        return cls(",
            *[f"            {name}={code}," for name, _, code in fields],
            "        )",
        ]
        self.classes[class_name(tag)] = "\n".join(lines)

    def module(self, source: str, commands: list[str], action_name: str) -> str:
        base_cmd = commands[0]
        # extra words of other commands in the file, e.g. `show chassis fpc pic-status` -> "pic-status"
        variants = [cmd.removeprefix(base_cmd).strip() for cmd in commands[1:] if cmd.startswith(base_cmd)]
        variant_type = f"Literal[{', '.join(repr(v) for v in variants)}] | None" if variants else ""
        actions = []
        for index, root in enumerate(self.schema.roots):
            cls = class_name(root)
            constants = [f"CMD: ClassVar[str] = {base_cmd!r}", f"TAG: ClassVar[str] = {root!r}"]
            if variants:
                constants += [
                    "",
                    "@classmethod",
                    f"def _cmd(cls, variant: {variant_type} = None) -> str:",
                    f"    if variant is not None and variant not in {tuple(variants)!r}:",
                    '        raise ValueError(f"{cls.CMD}: invalid variant: {variant!r}")',
                    '    return f"{cls.CMD} {variant}" if variant is not None else cls.CMD',
                ]
            self.generate_class(root, constants=constants, base="XmlFact")
            name = action_name if index == 0 else f"{action_name}_{field_name(root)}"
            if variants:
                signature = f"async def {name}(device: Device, variant: {variant_type} = None) -> {cls}:"
                body = f"    return await fetch(device, {cls}, {cls}.cmd(variant))"
            else:
                signature = f"async def {name}(device: Device) -> {cls}:"
                body = f"    return await fetch(device, {cls})"
            actions.append("\n".join(["@fetch_action", signature, body]))
        typing_names = ", ".join(["TYPE_CHECKING", "ClassVar", *(["Literal"] if variants else []), "Self"])
        header = [
            f'"""Generated by scripts/generate_fact_class.py from {source}; review and adjust.',
            "",
            "Commands:",
            *[f"- {cmd}" for cmd in commands],
            '"""',
            "",
            "from __future__ import annotations",
            "",
            *(["import dataclasses"] if any("dataclasses.field" in code for code in self.classes.values()) else []),
            "from dataclasses import dataclass",
            f"from typing import {typing_names}",
            "",
            "from eznet.device.action import fetch_action",
            "from eznet.device.jnpr.get.base import XmlFact, fetch",
            "",
            "if TYPE_CHECKING:",
            "    from lxml import etree",
            "",
            "    from eznet.device import Device",
        ]
        return "\n\n\n".join(["\n".join(header), *self.classes.values(), *actions]) + "\n"


def generate(source: Path, rules: Rules) -> str:
    sections = parse_sections(source.read_text())
    if not sections:
        raise click.ClickException(f"{source}: no `## <command> | display xml` sections")
    schema = Schema(rules)
    for _, xml in sections:
        schema.add(to_xml(xml))
    if not schema.roots:
        raise click.ClickException(f"{source}: no data elements in <rpc-reply>")
    return Generator(schema).module(str(source), [cmd for cmd, _ in sections], field_name(source.stem))


def ruff_format(code: str) -> str:
    result = subprocess.run(  # fixed arguments, no shell
        [sys.executable, "-m", "ruff", "format", "--stdin-filename", "generated.py", "-"],
        input=code,
        capture_output=True,
        text=True,
        check=False,
    )
    return result.stdout if result.returncode == 0 else code


@click.command(help="Generate a draft jnpr.get module from one outputs file.")
@click.argument("source", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option(
    "-o", "--output", type=click.Path(dir_okay=False, path_type=Path), help="Output .py file (default: stdout)."
)
@click.option("--rules", type=click.Path(exists=True, dir_okay=False, path_type=Path), default=DEFAULT_RULES)
@click.option("--no-format", is_flag=True, help="Don't run `ruff format` on the generated code.")
def main(source: Path, output: Path | None, rules: Path, no_format: bool) -> None:
    code = generate(source, Rules.load(rules))
    if not no_format:
        code = ruff_format(code)
    if output is None:
        click.echo(code, nl=False)
    else:
        output.write_text(code)
        click.echo(f"{output}: {len(code.splitlines())} lines", err=True)


if __name__ == "__main__":
    main()
