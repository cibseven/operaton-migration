#!/usr/bin/env python3
#
# Copyright CIB software GmbH and/or licensed to CIB software GmbH
# under one or more contributor license agreements. See the NOTICE file
# distributed with this work for additional information regarding copyright
# ownership. CIB software licenses this file to you under the Apache License,
# Version 2.0; you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
"""
Generate the OpenRewrite recipe that migrates a Maven project from Operaton
to CIB seven.

The script reads an Operaton source tree and a CIB seven source tree, derives
every mapping from them and only emits an entry when its target exists in the
CIB seven tree. Run it again with newer trees to regenerate the recipe.

    git clone --depth 1 --filter=blob:none --branch v2.2.2 \\
        https://github.com/operaton/operaton.git /tmp/operaton
    git clone --depth 1 --filter=blob:none --branch v3.0.0 \\
        https://github.com/cibseven/cibseven.git /tmp/cibseven
    python3 tools/generate_recipe.py --operaton /tmp/operaton --cibseven /tmp/cibseven

Outputs (relative to the repository root unless overridden):
  replace-operaton-with-cibseven.yml   the recipe
  tools/mapping-report.md              everything that was mapped and everything that was not

Only the Python 3 standard library is used.
"""

import argparse
import os
import re
import sys
import xml.etree.ElementTree as ET
from collections import OrderedDict, defaultdict

RECIPE_NAME = "org.cibseven.ReplaceOperatonWithCIBSeven"

POM_NS = {"m": "http://maven.apache.org/POM/4.0.0"}

# Directory names whose modules are tests, QA or examples and are therefore
# never mapped (matched against every path segment of the module directory).
EXCLUDED_DIR_SEGMENTS = {"qa", "starter-qa", "examples", "example", "node_modules", "target", ".git"}

# groupId exceptions that do not follow org.operaton.* -> org.cibseven.*
# (verified against the trees: Operaton jakarta-ee/* vs. CIB seven javaee/*).
GROUP_ID_EXCEPTIONS = {
    "org.operaton.bpm.jakartaee": "org.cibseven.bpm.javaee",
}

# artifactId exceptions that do not follow operaton-* -> cibseven-*.
ARTIFACT_ID_EXCEPTIONS = {
    # CIB seven has a single, JUnit 5 based test starter.
    "operaton-bpm-spring-boot-starter-test-junit5": "cibseven-bpm-spring-boot-starter-test",
    # Operaton's "webapp-neo" is its new UI; CIB seven's own UI (the Webclient)
    # ships as the plain webapp starter.
    "operaton-bpm-spring-boot-starter-webapp-neo": "cibseven-bpm-spring-boot-starter-webapp",
    "operaton-bpm-spring-boot-starter-webapp-neo-core": "cibseven-bpm-spring-boot-starter-webapp-core",
}

# The package segment that names the vendor-specific model extension packages
# (e.g. ...bpmn.instance.operaton -> ...bpmn.instance.cibseven).
OPERATON_SEGMENT = "operaton"
CIBSEVEN_SEGMENT = "cibseven"

JAVA_KEYWORDS = {
    "abstract", "assert", "boolean", "break", "byte", "case", "catch", "char", "class", "const",
    "continue", "default", "do", "double", "else", "enum", "extends", "final", "finally", "float",
    "for", "goto", "if", "implements", "import", "instanceof", "int", "interface", "long", "native",
    "new", "package", "private", "protected", "public", "return", "short", "static", "strictfp",
    "super", "switch", "synchronized", "this", "throw", "throws", "transient", "try", "void",
    "volatile", "while", "var", "record", "sealed", "non-sealed", "permits", "yield",
}


# ---------------------------------------------------------------------------
# Maven modules
# ---------------------------------------------------------------------------

class Module:
    def __init__(self, path, group_id, artifact_id, packaging, deploy_skip, relocation, parent_path):
        self.path = path
        self.group_id = group_id
        self.artifact_id = artifact_id
        self.packaging = packaging
        self.deploy_skip = deploy_skip  # True/False when set in this POM, None when inherited
        self.relocation = relocation
        self.parent_path = parent_path

    @property
    def ga(self):
        return (self.group_id, self.artifact_id)


def _text(element, tag):
    child = element.find("m:" + tag, POM_NS)
    return child.text.strip() if child is not None and child.text else None


def is_excluded_dir(rel_path):
    parts = [p for p in rel_path.replace(os.sep, "/").split("/") if p and p != "."]
    return any(p in EXCLUDED_DIR_SEGMENTS for p in parts)


def is_qa_artifact(artifact_id):
    return artifact_id.endswith("-qa") or "-qa-" in artifact_id


def scan_modules(root):
    """Return every Maven module of a source tree (including test/QA ones)."""
    modules = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in ("node_modules", "target", ".git", "src"))
        if "pom.xml" not in filenames:
            continue
        project = ET.parse(os.path.join(dirpath, "pom.xml")).getroot()
        parent = project.find("m:parent", POM_NS)
        group_id = _text(project, "groupId") or (_text(parent, "groupId") if parent is not None else None)
        artifact_id = _text(project, "artifactId")
        packaging = _text(project, "packaging") or "jar"
        deploy_skip = None
        props = project.find("m:properties", POM_NS)
        if props is not None:
            for prop in props:
                tag = prop.tag.split("}", 1)[-1]
                if tag in ("maven.deploy.skip", "skipNexusStagingDeployMojo"):
                    deploy_skip = (prop.text or "").strip() == "true"
        parent_path = None
        if parent is not None:
            relative = _text(parent, "relativePath")
            relative = "../pom.xml" if relative is None else relative
            if relative:
                candidate = os.path.normpath(os.path.join(dirpath, relative))
                if not candidate.endswith("pom.xml"):
                    candidate = os.path.join(candidate, "pom.xml")
                if os.path.isfile(candidate):
                    parent_path = os.path.relpath(os.path.dirname(candidate), root)
        relocation = project.find("m:distributionManagement/m:relocation", POM_NS) is not None
        modules.append(Module(os.path.relpath(dirpath, root), group_id, artifact_id, packaging,
                              deploy_skip, relocation, parent_path))
    # maven.deploy.skip is inherited from the parent POM unless a module sets it itself
    by_path = {m.path: m for m in modules}

    def effective_skip(module, seen=()):
        if module.deploy_skip is not None:
            return module.deploy_skip
        parent = by_path.get(module.parent_path)
        if parent is None or parent.path in seen:
            return False
        return effective_skip(parent, seen + (module.path,))

    for module in modules:
        module.deploy_skip = effective_skip(module)
    return modules


def is_shipped(module):
    """A module that is not a test/QA/example module and is not excluded from deployment."""
    return not (is_excluded_dir(module.path) or is_qa_artifact(module.artifact_id) or module.deploy_skip)


def map_group_id(group_id):
    if group_id in GROUP_ID_EXCEPTIONS:
        return GROUP_ID_EXCEPTIONS[group_id]
    if group_id == "org.operaton" or group_id.startswith("org.operaton."):
        return "org.cibseven" + group_id[len("org.operaton"):]
    return None


def map_artifact_id(artifact_id):
    if artifact_id in ARTIFACT_ID_EXCEPTIONS:
        return ARTIFACT_ID_EXCEPTIONS[artifact_id]
    if artifact_id.startswith("operaton-"):
        return "cibseven-" + artifact_id[len("operaton-"):]
    return None


def map_modules(op_modules, c7_modules):
    """Map every shipped Operaton module onto the CIB seven tree.

    Returns (mapped, unmapped). mapped: list of (op_module, c7_module, rule);
    unmapped: list of (op_module, reason).
    """
    c7_by_ga = {m.ga: m for m in c7_modules}
    mapped, unmapped = [], []
    for op in sorted(op_modules, key=lambda m: m.path):
        if not is_shipped(op):
            continue
        new_group = map_group_id(op.group_id)
        new_artifact = map_artifact_id(op.artifact_id)
        if new_group is None or new_artifact is None:
            unmapped.append((op, "coordinates do not follow org.operaton.*:operaton-* (internal build module)"))
            continue
        target = c7_by_ga.get((new_group, new_artifact))
        if target is None:
            unmapped.append((op, "no %s:%s in the CIB seven tree" % (new_group, new_artifact)))
            continue
        if not is_shipped(target):
            unmapped.append((op, "%s:%s is a test/QA module or not deployed in the CIB seven tree"
                             % (new_group, new_artifact)))
            continue
        if target.relocation or re.search(r"-[47]$", target.artifact_id):
            unmapped.append((op, "%s:%s is a relocation POM" % (new_group, new_artifact)))
            continue
        rule = "exception" if (op.group_id in GROUP_ID_EXCEPTIONS or op.artifact_id in ARTIFACT_ID_EXCEPTIONS) else "rule"
        mapped.append((op, target, rule))
    return mapped, unmapped


# ---------------------------------------------------------------------------
# Java source index
# ---------------------------------------------------------------------------

class JavaType:
    def __init__(self, package, qualified_name, kind, public, path):
        self.package = package
        self.qualified_name = qualified_name  # Outer.Inner (without package)
        self.kind = kind
        self.public = public
        self.path = path
        self.fields = set()
        self.methods = set()
        self.arities = {}         # method name -> set of parameter counts
        self.deprecated = set()   # (method name, parameter count) annotated with @Deprecated

    @property
    def fqn(self):
        return (self.package + "." if self.package else "") + self.qualified_name

    @property
    def simple_name(self):
        return self.qualified_name.rsplit(".", 1)[-1]


def strip_comments_and_literals(src):
    """Replace comments by a blank and the content of string/char literals by nothing."""
    out = []
    i, n = 0, len(src)
    while i < n:
        c = src[i]
        if c == "/" and i + 1 < n and src[i + 1] == "/":
            j = src.find("\n", i)
            i = n if j < 0 else j
            out.append(" ")
        elif c == "/" and i + 1 < n and src[i + 1] == "*":
            j = src.find("*/", i + 2)
            i = n if j < 0 else j + 2
            out.append(" ")
        elif src.startswith('"""', i):
            j = src.find('"""', i + 3)
            while j > 0 and src[j - 1] == "\\":
                j = src.find('"""', j + 1)
            i = n if j < 0 else j + 3
            out.append('""')
        elif c == '"' or c == "'":
            j = i + 1
            while j < n and src[j] != c:
                j += 2 if src[j] == "\\" else 1
            i = j + 1
            out.append(c + c)
        else:
            out.append(c)
            i += 1
    return "".join(out)


TYPE_DECL = re.compile(
    r"(?<![\w.$@])(?:(@\s*interface)|(class|interface|enum))\s+([A-Za-z_$][\w$]*)"
    r"|(?<![\w.$])record\s+([A-Za-z_$][\w$]*)\s*(?:<[^{;]*?>)?\s*\(")
PACKAGE_DECL = re.compile(r"^\s*package\s+([\w.]+)\s*;", re.M)
IDENT = re.compile(r"[A-Za-z_$][\w$]*")


def _match_braces(text):
    pairs, stack = {}, []
    for i, c in enumerate(text):
        if c == "{":
            stack.append(i)
        elif c == "}" and stack:
            pairs[stack.pop()] = i
    return pairs


def _flatten_body(text, start, end):
    """Member-level text of a type body: nested blocks become \\0, parentheses lose their content."""
    out, depth = [], 0
    for i in range(start, end):
        c = text[i]
        if c == "{":
            if depth == 0:
                out.append("\0")
            depth += 1
        elif c == "}":
            depth -= 1
        elif depth == 0:
            out.append(c)
    flat = "".join(out)
    result, pdepth = [], 0
    for c in flat:
        if c == "(":
            if pdepth == 0:
                result.append("()")
            pdepth += 1
        elif c == ")":
            pdepth -= 1
        elif pdepth == 0:
            result.append(c)
    return "".join(result)


ANNOTATION = re.compile(r"@\s*[\w$.]+\s*(?:\(\))?")


def _members(flat, kind, simple_name):
    fields, methods = set(), set()
    body = flat
    if kind == "enum":
        head, sep, rest = flat.partition(";")
        for piece in head.replace("\0", "").split(","):
            piece = ANNOTATION.sub(" ", piece).strip()
            m = IDENT.match(piece)
            if m:
                fields.add(m.group(0))
        body = rest if sep else ""
    for segment in re.split(r"[;\0]", body):
        segment = ANNOTATION.sub(" ", segment).strip()
        if not segment or re.search(r"(?<![\w$])(class|interface|enum|record)\s", segment):
            continue
        eq = segment.find("=")
        par = segment.find("()")
        if par >= 0 and (eq < 0 or par < eq):
            m = re.search(r"([A-Za-z_$][\w$]*)\s*\(\)", segment)
            before = segment[:m.start()].rstrip() if m else ""
            if m and before and (before[-1].isalnum() or before[-1] in "_$>]") \
                    and not re.search(r"(?<![\w$])new$", before) and m.group(1) != simple_name:
                methods.add(m.group(1))
            continue
        if eq >= 0:
            for decl in re.finditer(r"([A-Za-z_$][\w$]*)\s*(?:\[\s*\]\s*)*=(?!=)", segment):
                if decl.group(1) not in JAVA_KEYWORDS:
                    fields.add(decl.group(1))
            continue
        ids = IDENT.findall(segment)
        if len(ids) >= 2 and ids[-1] not in JAVA_KEYWORDS:
            fields.add(ids[-1])
    return fields, methods


FULL_ANNOTATION = re.compile(r"@\s*([\w$.]+)(?:\s*\((?:[^()]|\([^()]*\))*\))?")


def _member_text(text, start, end):
    """Member-level text of a type body with nested blocks replaced by \\0; parentheses keep their content.

    Braces and semicolons inside parentheses (annotation arrays, lambdas in initializers) are blanked.
    """
    out, depth, pdepth = [], 0, 0
    for i in range(start, end):
        c = text[i]
        if depth == 0 and c == "(":
            pdepth += 1
        elif depth == 0 and c == ")":
            pdepth -= 1
        if depth == 0 and pdepth > 0:
            out.append(" " if c in "{};" else c)
        elif c == "{":
            if depth == 0:
                out.append("\0")
            depth += 1
        elif c == "}":
            depth -= 1
        elif depth == 0:
            out.append(c)
    return "".join(out)


def _arity(params):
    params = params.strip()
    if not params:
        return 0
    count, depth = 1, 0
    for c in params:
        if c == "<":
            depth += 1
        elif c == ">":
            depth -= 1
        elif c == "," and depth == 0:
            count += 1
    return count


def _signatures(member_text, simple_name):
    """(name, parameter count, deprecated) of the methods declared in a type body."""
    found = []
    for segment in re.split(r"[;\0]", member_text):
        names = [m.group(1).rsplit(".", 1)[-1] for m in FULL_ANNOTATION.finditer(segment)]
        segment = FULL_ANNOTATION.sub(" ", segment).strip()
        if re.search(r"(?<![\w$])(class|interface|enum|record)\s", segment):
            continue
        m = re.search(r"([A-Za-z_$][\w$]*)\s*\(([^()]*)\)", segment)
        if not m or "=" in segment[:m.start()]:
            continue
        before = segment[:m.start()].rstrip()
        if before and (before[-1].isalnum() or before[-1] in "_$>]") \
                and not re.search(r"(?<![\w$])new$", before) and m.group(1) != simple_name:
            found.append((m.group(1), _arity(m.group(2)), "Deprecated" in names))
    return found


def parse_java(path):
    with open(path, encoding="utf-8", errors="replace") as fh:
        text = strip_comments_and_literals(fh.read())
    pkg_match = PACKAGE_DECL.search(text)
    package = pkg_match.group(1) if pkg_match else ""
    pairs = _match_braces(text)
    opens = sorted(pairs)
    decls = []
    for m in TYPE_DECL.finditer(text):
        if m.group(4):
            name, kind = m.group(4), "record"
        elif m.group(1):
            name, kind = m.group(3), "annotation"
        else:
            name, kind = m.group(3), m.group(2)
        body_open = text.find("{", m.end())
        if body_open < 0 or body_open not in pairs:
            continue
        mod_start = max(text.rfind(";", 0, m.start()), text.rfind("{", 0, m.start()),
                        text.rfind("}", 0, m.start())) + 1
        modifiers = text[mod_start:m.start()]
        decls.append((m.start(), body_open, pairs[body_open], name, kind,
                      re.search(r"(?<![\w$])public(?![\w$])", modifiers) is not None))
    types = []
    by_open = {}
    for start, body_open, body_close, name, kind, public in decls:
        # innermost enclosing brace pair of the declaration
        enclosing = None
        for o in opens:
            if o >= start:
                break
            if pairs[o] > start:
                enclosing = o
        if enclosing is None:
            qualified = name
        elif enclosing in by_open:
            outer = by_open[enclosing]
            qualified = outer.qualified_name + "." + name
            public = public or outer.kind in ("interface", "annotation")
            public = public and outer.public
        else:
            continue  # local or anonymous class
        jt = JavaType(package, qualified, kind, public, path)
        flat = _flatten_body(text, body_open + 1, body_close)
        jt.fields, jt.methods = _members(flat, kind, name)
        for method, arity, deprecated in _signatures(_member_text(text, body_open + 1, body_close), name):
            jt.arities.setdefault(method, set()).add(arity)
            if deprecated:
                jt.deprecated.add((method, arity))
        by_open[body_open] = jt
        types.append(jt)
    return types


def java_source_dirs(root, modules):
    dirs = []
    for module in modules:
        d = os.path.join(root, module.path, "src", "main", "java")
        if os.path.isdir(d):
            dirs.append((module, d))
    return dirs


def index_java(root, modules):
    """Index every Java type of the given modules: fqn -> JavaType."""
    index = {}
    for module, src_dir in java_source_dirs(root, modules):
        for dirpath, _, filenames in os.walk(src_dir):
            for fn in sorted(filenames):
                if fn.endswith(".java") and fn != "package-info.java" and fn != "module-info.java":
                    for jt in parse_java(os.path.join(dirpath, fn)):
                        jt.module = module
                        index.setdefault(jt.fqn, jt)
    return index


# ---------------------------------------------------------------------------
# Name mapping
# ---------------------------------------------------------------------------

# Verified package renames beyond org.operaton -> org.cibseven, filled by find_renamed_packages().
PACKAGE_RENAMES = {}


def map_root_package(package):
    if package == "org.operaton" or package.startswith("org.operaton."):
        return "org.cibseven" + package[len("org.operaton"):]
    return package


def map_package(package):
    if package in PACKAGE_RENAMES:
        return PACKAGE_RENAMES[package]
    return ".".join(CIBSEVEN_SEGMENT if s == OPERATON_SEGMENT else s for s in map_root_package(package).split("."))


def map_type_name(name):
    return name.replace("Operaton", "Camunda")


def map_fqn(java_type):
    return map_package(java_type.package) + "." + ".".join(
        map_type_name(n) for n in java_type.qualified_name.split("."))


def map_member_name(name):
    return name.replace("Operaton", "Camunda").replace("operaton", "camunda").replace("OPERATON", "CAMUNDA")


def rewrite_fqn(java_type):
    """OpenRewrite notation: nested types are separated by '$'."""
    return (java_type.package + "." if java_type.package else "") + java_type.qualified_name.replace(".", "$")


# ---------------------------------------------------------------------------
# Analysis
# ---------------------------------------------------------------------------

def analyse(operaton_root, cibseven_root):
    op_modules_all = scan_modules(operaton_root)
    c7_modules_all = scan_modules(cibseven_root)
    mapped_modules, unmapped_modules = map_modules(op_modules_all, c7_modules_all)

    op_shipped = [m for m in op_modules_all if is_shipped(m)]
    c7_shipped = [m for m in c7_modules_all if is_shipped(m)]
    op_index = index_java(operaton_root, op_shipped)
    c7_index = index_java(cibseven_root, c7_shipped)

    # f) packages first: every later step maps names through them ---------
    PACKAGE_RENAMES.clear()
    renamed_packages = find_renamed_packages(op_index, c7_index)
    PACKAGE_RENAMES.update((old, new) for old, new, _ in renamed_packages)

    # e) types whose simple name contains "Operaton" -----------------------
    types, unmapped_types = [], []
    for fqn, jt in sorted(op_index.items()):
        # only types whose own name contains "Operaton"; nested types of a renamed type keep their name
        if "Operaton" not in jt.simple_name:
            continue
        target = map_fqn(jt)
        if target in c7_index:
            types.append((jt, c7_index[target]))
        else:
            unmapped_types.append((jt, target))

    # c) constants OPERATON_* ---------------------------------------------
    constants, unmapped_constants = [], []
    for fqn, jt in sorted(op_index.items()):
        target_type = c7_index.get(map_fqn(jt))
        for field in sorted(jt.fields):
            if not field.startswith("OPERATON_"):
                continue
            new_field = "CAMUNDA_" + field[len("OPERATON_"):]
            if target_type is not None and new_field in target_type.fields:
                constants.append((jt, field, new_field, target_type))
            else:
                unmapped_constants.append((jt, field, new_field, map_fqn(jt), target_type is not None))

    # d) methods whose name contains operaton/Operaton --------------------
    method_hits = defaultdict(list)     # name -> [(op type, c7 type)]
    method_misses = defaultdict(list)   # name -> [(op type, mapped fqn, type exists)]
    for fqn, jt in sorted(op_index.items()):
        target_type = c7_index.get(map_fqn(jt))
        for method in sorted(jt.methods):
            if not ("Operaton" in method or "operaton" in method):
                continue
            new_method = map_member_name(method)
            if target_type is not None and new_method in target_type.methods:
                method_hits[method].append((jt, target_type))
            else:
                method_misses[method].append((jt, map_fqn(jt), target_type is not None))
    methods = OrderedDict((name, map_member_name(name)) for name in sorted(method_hits))
    unmapped_methods = OrderedDict((name, method_misses[name]) for name in sorted(method_misses)
                                   if name not in method_hits)
    partial_methods = OrderedDict((name, method_misses[name]) for name in sorted(method_misses)
                                  if name in method_hits)

    # Operaton-only public API: public types (outside *.impl.* packages) without counterpart
    operaton_only = []
    c7_by_simple = defaultdict(list)
    for jt in c7_index.values():
        c7_by_simple[jt.simple_name].append(jt.fqn)
    for fqn, jt in sorted(op_index.items()):
        if not jt.public or "." in jt.qualified_name:
            continue
        if re.search(r"(^|\.)impl(\.|$)", jt.package):
            continue
        if map_fqn(jt) in c7_index:
            continue
        operaton_only.append((jt, sorted(c7_by_simple.get(map_type_name(jt.simple_name), []))))

    # d) methods that Operaton renamed and still has, deprecated, under their CIB seven name ---------
    alias_renames = find_alias_renames(op_index, c7_index)
    renamed_signatures = {(jt.fqn, m, a) for jt, m, a, _ in alias_renames}

    # methods of mapped public API types without a counterpart (same name after Operaton -> Camunda
    # and same number of parameters), apart from the ones renamed above
    method_gaps = []
    for fqn, jt in sorted(op_index.items()):
        if not is_public_api(jt):
            continue
        target = c7_index.get(map_fqn(jt))
        if target is None:
            continue
        missing = []
        for method, arities in sorted(jt.arities.items()):
            if method in OBJECT_METHODS:
                continue
            for arity in sorted(arities):
                if arity not in target.arities.get(map_member_name(method), ()) \
                        and (jt.fqn, method, arity) not in renamed_signatures:
                    missing.append((method, arity))
        if missing:
            method_gaps.append((jt, missing))

    # g) SPI files ------------------------------------------------------------
    spi_names = set()
    for dirpath, dirnames, filenames in os.walk(operaton_root):
        dirnames[:] = [d for d in dirnames if d not in ("node_modules", "target", ".git")]
        if dirpath.replace(os.sep, "/").endswith("META-INF/services"):
            spi_names.update(f for f in filenames if f.startswith("org.operaton."))
    spi, unmapped_spi = [], []
    for name in sorted(spi_names):
        op_type = op_index.get(name.replace("$", "."))
        if op_type is None:
            unmapped_spi.append((name, "not a type of a shipped Operaton module (test-only SPI)"))
            continue
        target = map_fqn(op_type)
        if target in c7_index:
            spi.append((name, target))
        else:
            unmapped_spi.append((name, "no %s in the CIB seven tree" % target))

    # namespaces and configuration prefixes read from the sources ----------
    namespaces = []
    for model in ("bpmn", "cmmn", "dmn"):
        op_constants = read_string_constants(
            os.path.join(operaton_root, "model-api", "%s-model" % model, "src", "main", "java",
                         "org", "operaton", "bpm", "model", model, "impl", "%sModelConstants.java" % model.capitalize()))
        c7_constants = read_string_constants(
            os.path.join(cibseven_root, "model-api", "%s-model" % model, "src", "main", "java",
                         "org", "cibseven", "bpm", "model", model, "impl", "%sModelConstants.java" % model.capitalize()))
        namespaces.append((model, op_constants["OPERATON_NS"], c7_constants["CAMUNDA_NS"]))

    op_prefix = read_string_constants(os.path.join(
        operaton_root, "spring-boot-starter", "starter", "src", "main", "java", "org", "operaton", "bpm",
        "spring", "boot", "starter", "property", "OperatonBpmProperties.java"))["PREFIX"]
    c7_prefix = read_string_constants(os.path.join(
        cibseven_root, "spring-boot-starter", "starter", "src", "main", "java", "org", "cibseven", "bpm",
        "spring", "boot", "starter", "property", "CamundaBpmProperties.java"))["PREFIX"]

    op_cfg = find_default_cfg_resource(os.path.join(
        operaton_root, "engine", "src", "main", "java", "org", "operaton", "bpm", "engine"))
    c7_cfg = find_default_cfg_resource(os.path.join(
        cibseven_root, "engine", "src", "main", "java", "org", "cibseven", "bpm", "engine"))

    return {
        "op_modules_all": op_modules_all,
        "c7_modules_all": c7_modules_all,
        "modules": mapped_modules,
        "unmapped_modules": unmapped_modules,
        "types": types,
        "unmapped_types": unmapped_types,
        "constants": constants,
        "unmapped_constants": unmapped_constants,
        "methods": methods,
        "method_hits": method_hits,
        "unmapped_methods": unmapped_methods,
        "partial_methods": partial_methods,
        "subpackages": renamed_packages,
        "operaton_only": operaton_only,
        "method_gaps": method_gaps,
        "alias_renames": alias_renames,
        "spi": spi,
        "unmapped_spi": unmapped_spi,
        "namespaces": namespaces,
        "prefix": (op_prefix, c7_prefix),
        "cfg": (op_cfg, c7_cfg),
        "op_index": op_index,
        "c7_index": c7_index,
    }


OBJECT_METHODS = {"equals", "hashCode", "toString"}

DEPRECATED_DOC = re.compile(r"/\*\*((?:(?!\*/).)*)\*/\s*(?:@[\w.]+(?:\([^)]*\))?\s*)*[^;{}()=]*?\b(\w+)\s*\(", re.S)


def deprecated_aliases(path):
    """method -> deprecated methods of the same file whose javadoc says to use it instead."""
    with open(path, encoding="utf-8", errors="replace") as fh:
        src = fh.read()
    aliases = defaultdict(set)
    for m in DEPRECATED_DOC.finditer(src):
        if "@deprecated" in m.group(1):
            for link in re.findall(r"\{@link\s+#(\w+)", m.group(1)):
                aliases[link].add(m.group(2))
    return aliases


def is_public_api(java_type):
    return java_type.public and not re.search(r"(^|\.)impl(\.|$)", java_type.package)


def _spelling(name):
    return name.replace("_", "").lower()


def find_alias_renames(op_index, c7_index):
    """Methods M that Operaton renamed from D, keeping D as a deprecated alias, where CIB seven only has D.

    D counts as the old name of M when Operaton's javadoc of D says to use M instead, or when D and M differ
    only in case and underscores (get_links/getLinks). Both need the same number of parameters; a name that
    differs only in spelling wins over the javadoc, which is not always right. Returns
    [(operaton type, M, parameter count, D)].
    """
    renames = []
    for fqn, jt in sorted(op_index.items()):
        if not is_public_api(jt):
            continue
        target = c7_index.get(map_fqn(jt))
        if target is None:
            continue
        links = deprecated_aliases(jt.path)
        best = {}
        for old, arity in sorted(jt.deprecated):
            if arity not in target.arities.get(old, ()):
                continue
            for new, arities in sorted(jt.arities.items()):
                if new == old or arity not in arities or (new, arity) in jt.deprecated:
                    continue
                if arity in target.arities.get(map_member_name(new), ()):
                    continue
                if _spelling(new) == _spelling(old):
                    rank = 0
                elif old in links.get(new, ()):
                    rank = 1
                else:
                    continue
                if (new, arity) not in best or rank < best[(new, arity)][0]:
                    best[(new, arity)] = (rank, old)
        for (new, arity), (_, old) in sorted(best.items()):
            if arity > 0 and len(jt.arities[new]) > 1:
                raise SystemExit("%s.%s is overloaded; a method pattern with (..) would rename every overload"
                                 % (jt.fqn, new))
            renames.append((jt, new, arity, old))
    return renames


def find_renamed_packages(op_index, c7_index):
    """Operaton packages whose CIB seven counterpart is not just org.operaton -> org.cibseven.

    Two kinds are recognised, and each one is only accepted when the CIB seven package
    contains the (renamed) types of the Operaton package:
      - a package segment "operaton" that is "cibseven" in CIB seven (model extension packages),
      - a package that differs only in upper/lower case (e.g. hal.processdefinition vs. hal.processDefinition).
    Returns [(operaton package, cibseven package, reason)].
    """
    op_types, c7_types = defaultdict(set), defaultdict(set)
    for jt in op_index.values():
        op_types[jt.package].add(jt.qualified_name)
    for jt in c7_index.values():
        c7_types[jt.package].add(jt.qualified_name)
    c7_lower = defaultdict(list)
    for pkg in c7_types:
        c7_lower[pkg.lower()].append(pkg)
    renamed = []
    for pkg in sorted(op_types):
        plain = map_root_package(pkg)
        if plain in c7_types:
            continue
        segment_renamed = ".".join(CIBSEVEN_SEGMENT if s == OPERATON_SEGMENT else s for s in plain.split("."))
        if segment_renamed != plain and segment_renamed in c7_types:
            target, reason = segment_renamed, 'package segment "%s" -> "%s"' % (OPERATON_SEGMENT, CIBSEVEN_SEGMENT)
        elif len(c7_lower.get(plain.lower(), [])) == 1:
            target, reason = c7_lower[plain.lower()][0], "package name differs in case"
        else:
            continue
        # top-level types only: nested helper classes may be anonymous on the other side
        expected = {map_type_name(q) for q in op_types[pkg] if "." not in q}
        if expected <= c7_types[target]:
            renamed.append((pkg, target, reason))
        else:
            missing = sorted(expected - c7_types[target])
            raise SystemExit("package %s -> %s: types missing in CIB seven: %s" % (pkg, target, missing))
    return renamed


def read_string_constants(path):
    with open(path, encoding="utf-8") as fh:
        src = fh.read()
    return dict(re.findall(r"static\s+final\s+String\s+(\w+)\s*=\s*\"([^\"]*)\"", src))


def find_default_cfg_resource(engine_dir):
    """The default engine configuration resource name passed to ProcessEngines/ProcessEngineConfiguration."""
    found = set()
    for dirpath, _, filenames in os.walk(engine_dir):
        for fn in filenames:
            if fn in ("ProcessEngines.java", "ProcessEngineConfiguration.java", "ProcessEngineConfigurationFactoryImpl.java"):
                with open(os.path.join(dirpath, fn), encoding="utf-8") as fh:
                    code = strip_comments_and_literals_keep_strings(fh.read())
                found.update(n for n in re.findall(r"\"([\w.-]+\.cfg\.xml)\"", code) if n != "activiti.cfg.xml")
    if len(found) != 1:
        raise SystemExit("cannot determine the default *.cfg.xml in %s: %s" % (engine_dir, sorted(found)))
    return found.pop()


def strip_comments_and_literals_keep_strings(src):
    src = re.sub(r"/\*.*?\*/", " ", src, flags=re.S)
    return re.sub(r"//[^\n]*", " ", src)


# ---------------------------------------------------------------------------
# YAML output
# ---------------------------------------------------------------------------

def q(value):
    """Double-quoted YAML scalar."""
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def generate_yaml(result, version, operaton_tag, cibseven_tag):
    out = []
    w = out.append
    w("# Generated by tools/generate_recipe.py from Operaton %s and CIB seven %s. Do not edit by hand." % (operaton_tag, cibseven_tag))
    w("---")
    w("type: specs.openrewrite.org/v1beta/recipe")
    w("name: %s" % RECIPE_NAME)
    w("displayName: Migrate from Operaton to CIB seven")
    w("description: >-")
    w("  Replaces Operaton %s with CIB seven %s: Maven properties and coordinates, Operaton-named" % (operaton_tag, version))
    w("  constants, methods and types, Java packages, BPMN/DMN/CMMN namespaces and Spring Boot configuration.")
    w("recipeList:")

    # a) properties
    w("")
    w("  ## a) Maven properties")
    for old, new in (("operaton.version", "cibseven.version"), ("version.operaton", "version.cibseven")):
        w("  - org.openrewrite.maven.RenamePropertyKey:")
        w("      oldKey: %s" % old)
        w("      newKey: %s" % new)
        w("  - org.openrewrite.maven.ChangePropertyValue:")
        w("      key: %s" % new)
        w("      newValue: %s" % version)

    # b) coordinates
    w("")
    w("  ## b) Maven coordinates (%d modules)" % len(result["modules"]))
    for recipe in ("ChangeManagedDependencyGroupIdAndArtifactId", "ChangeDependencyGroupIdAndArtifactId"):
        for op, c7, rule in result["modules"]:
            w("  - org.openrewrite.maven.%s:" % recipe)
            w("      oldGroupId: %s" % op.group_id)
            w("      oldArtifactId: %s" % op.artifact_id)
            w("      newGroupId: %s" % c7.group_id)
            w("      newArtifactId: %s" % c7.artifact_id)

    # c) constants
    w("")
    w("  ## c) Constants OPERATON_* -> CAMUNDA_* (%d)" % len(result["constants"]))
    # Both names use the Operaton owner: types and packages are changed further down.
    for jt, field, new_field, _ in result["constants"]:
        owner = rewrite_fqn(jt)
        w("  - org.openrewrite.java.ReplaceConstantWithAnotherConstant:")
        w("      existingFullyQualifiedConstantName: %s.%s" % (owner, field))
        w("      fullyQualifiedConstantName: %s.%s" % (owner, new_field))

    # d) methods
    w("")
    w("  ## d) Methods *Operaton* -> *Camunda* (%d)" % len(result["methods"]))
    for old, new in result["methods"].items():
        w("  - org.openrewrite.java.ChangeMethodName:")
        w("      methodPattern: %s" % q("org.operaton..* %s(..)" % old))
        w("      newMethodName: %s" % new)
        w("      matchOverrides: true")

    w("")
    w("  ## d) Methods that Operaton renamed and still has, deprecated, under their CIB seven name (%d)"
      % len(result["alias_renames"]))
    for jt, new, arity, old in result["alias_renames"]:
        w("  - org.openrewrite.java.ChangeMethodName:")
        w("      methodPattern: %s" % q("%s %s(%s)" % (rewrite_fqn(jt), new, "" if arity == 0 else "..")))
        w("      newMethodName: %s" % old)
        w("      matchOverrides: true")

    # e) types
    w("")
    w("  ## e) Types Operaton* -> Camunda* (%d)" % len(result["types"]))
    for jt, c7 in result["types"]:
        w("  - org.openrewrite.java.ChangeType:")
        w("      oldFullyQualifiedTypeName: %s" % rewrite_fqn(jt))
        w("      newFullyQualifiedTypeName: %s" % rewrite_fqn(c7))

    # f) packages
    w("")
    w("  ## f) Packages")
    for old, new, _ in result["subpackages"]:
        w("  - org.openrewrite.java.ChangePackage:")
        w("      oldPackageName: %s" % old)
        w("      newPackageName: %s" % new)
    w("  - org.openrewrite.java.ChangePackage:")
    w("      oldPackageName: org.operaton")
    w("      newPackageName: org.cibseven")
    w("      recursive: true")

    # g) text and configuration
    w("")
    w("  ## g) BPMN, DMN and CMMN files")
    model_files = "**/*.bpmn;**/*.dmn;**/*.cmmn;**/*.bpmn20.xml;**/*.dmn11.xml;**/*.cmmn11.xml"
    for model, op_ns, c7_ns in result["namespaces"]:
        w("  - org.openrewrite.text.FindAndReplace:")
        w("      find: %s" % q(op_ns))
        w("      replace: %s" % q(c7_ns))
        w("      filePattern: %s" % q(model_files))
    w("  - org.openrewrite.text.FindAndReplace:")
    w("      find: \"xmlns:operaton=\"")
    w("      replace: \"xmlns:camunda=\"")
    w("      filePattern: %s" % q(model_files))
    w("  - org.openrewrite.text.FindAndReplace:")
    w("      find: %s" % q(r"(?<=[<\s/])operaton:(?=[A-Za-z_])"))
    w("      replace: \"camunda:\"")
    w("      regex: true")
    w("      filePattern: %s" % q(model_files))

    # ChangeType covers Java, properties and YAML files but not XML, service or model files: the renamed
    # types get their own replacement there, before the package-only replacement below.
    text_type_files = "**/*.xml;**/*.bpmn;**/*.dmn;**/*.cmmn;**/META-INF/services/**;**/META-INF/spring/**"
    w("")
    w("  ## g) Renamed types in XML, service and process model files (%d)" % len(result["types"]))
    for jt, c7 in result["types"]:
        w("  - org.openrewrite.text.FindAndReplace:")
        w("      find: %s" % q(re.escape(jt.fqn) + r"(?![\w])"))
        w("      replace: %s" % c7.fqn)
        w("      regex: true")
        w("      filePattern: %s" % q(text_type_files))

    w("")
    w("  ## g) org.operaton -> org.cibseven in XML, YAML, properties, service files and process models")
    for pattern in ("**/*.xml", "**/*.{yml,yaml}", "**/*.properties", "**/META-INF/services/**", "**/META-INF/spring/**",
                    "**/*.bpmn;**/*.dmn;**/*.cmmn"):
        w("  - org.openrewrite.text.FindAndReplace:")
        w("      find: %s" % q(r"org\.operaton(?![\w-])"))
        w("      replace: org.cibseven")
        w("      regex: true")
        w("      filePattern: %s" % q(pattern))

    op_prefix, c7_prefix = result["prefix"]
    op_root, c7_root = op_prefix.split(".")[0], c7_prefix.split(".")[0]
    app_files = "**/application*.{yml,yaml,properties}"
    w("")
    w("  ## g) Spring Boot configuration (%s.* -> %s.*)" % (op_prefix, c7_prefix))
    w("  - org.openrewrite.text.FindAndReplace:")
    w("      find: %s" % q(r"(?<![\w.-])" + re.escape(op_prefix) + r"(?![\w-])"))
    w("      replace: %s" % c7_prefix)
    w("      regex: true")
    w("      filePattern: %s" % q(app_files))
    w("  - org.openrewrite.text.FindAndReplace:")
    w("      find: %s" % q("^%s:" % op_root))
    w("      replace: %s" % q("%s:" % c7_root))
    w("      regex: true")
    w("      multiline: true")
    w("      filePattern: %s" % q("**/application*.{yml,yaml}"))
    w("  - org.openrewrite.text.FindAndReplace:")
    w("      find: %s" % q(op_prefix.upper().replace(".", "_") + "_"))
    w("      replace: %s" % q(c7_prefix.upper().replace(".", "_") + "_"))
    w("      filePattern: %s" % q(app_files))

    op_cfg, c7_cfg = result["cfg"]
    w("")
    w("  ## g) Renamed files")
    w("  - org.openrewrite.RenameFile:")
    w("      fileMatcher: %s" % q("**/" + op_cfg))
    w("      fileName: %s" % c7_cfg)
    for name, target in result["spi"]:
        w("  - org.openrewrite.RenameFile:")
        w("      fileMatcher: %s" % q("**/META-INF/services/" + name))
        w("      fileName: %s" % target)
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------

def recipe_counts(yaml_text):
    """(section, recipe, count) in the order of the recipe, from the "## x)" comments of the YAML."""
    counts, section = OrderedDict(), ""
    for line in yaml_text.splitlines():
        heading = re.match(r"\s*## (\w)\) ", line)
        if heading:
            section = heading.group(1)
            continue
        entry = re.match(r"\s*- (org\.openrewrite\.[\w.]+):", line)
        if entry:
            key = (section, entry.group(1).rsplit(".", 1)[1])
            counts[key] = counts.get(key, 0) + 1
    return [(sec, recipe, n) for (sec, recipe), n in counts.items()]


def generate_report(result, version, operaton_tag, cibseven_tag, yaml_text):
    out = []
    w = out.append
    w("# Mapping report: Operaton %s -> CIB seven %s" % (operaton_tag, cibseven_tag))
    w("")
    w("Generated by `tools/generate_recipe.py`. Every entry of the recipe was checked against both source")
    w("trees; this file lists what was mapped and, more importantly, what was not.")
    w("")
    w("## Summary")
    w("")
    w("Operaton %s -> CIB seven %s. Recipe entries per section and recipe type:" % (operaton_tag, version))
    w("")
    w("| Section | Recipe | Entries |")
    w("|---|---|---|")
    for section, recipe, count in recipe_counts(yaml_text):
        w("| %s | `%s` | %d |" % (section, recipe, count))
    w("| | **total** | **%d** |" % sum(c for _, _, c in recipe_counts(yaml_text)))
    w("")

    w("## b) Maven coordinates")
    w("")
    w("| Operaton | CIB seven | |")
    w("|---|---|---|")
    for op, c7, rule in result["modules"]:
        w("| `%s:%s` | `%s:%s` | %s |" % (op.group_id, op.artifact_id, c7.group_id, c7.artifact_id,
                                         "exception" if rule == "exception" else ""))
    w("")
    w("### Not mapped")
    w("")
    w("| Operaton module | Reason |")
    w("|---|---|")
    for op, reason in result["unmapped_modules"]:
        w("| `%s:%s` (`%s`) | %s |" % (op.group_id, op.artifact_id, op.path, reason))
    w("")

    w("## c) Constants without a CAMUNDA_* counterpart")
    w("")
    w("| Operaton constant | Expected in CIB seven |")
    w("|---|---|")
    for jt, field, new_field, target, type_exists in result["unmapped_constants"]:
        w("| `%s.%s` | `%s.%s`%s |" % (jt.fqn, field, target, new_field, "" if type_exists else " (type missing)"))
    w("")

    w("## d) Methods without a Camunda-named counterpart")
    w("")
    w("| Operaton method | Declared in | Expected |")
    w("|---|---|---|")
    for name, misses in result["unmapped_methods"].items():
        for jt, target, type_exists in misses:
            w("| `%s` | `%s` | `%s.%s`%s |" % (name, jt.fqn, target, map_member_name(name),
                                             "" if type_exists else " (type missing)"))
    if result["partial_methods"]:
        w("")
        w("Methods that are mapped by name although some declaring types have no counterpart:")
        w("")
        for name, misses in result["partial_methods"].items():
            for jt, target, type_exists in misses:
                w("- `%s` in `%s` (no `%s.%s`)" % (name, jt.fqn, target, map_member_name(name)))
    w("")

    w("## e) Operaton-named types without a counterpart")
    w("")
    w("| Operaton type | Expected in CIB seven |")
    w("|---|---|")
    for jt, target in result["unmapped_types"]:
        w("| `%s` | `%s` |" % (jt.fqn, target))
    w("")

    w("## Operaton-only public API")
    w("")
    w("Public top-level types outside `impl` packages of shipped Operaton modules that have no counterpart")
    w("(same name after `org.operaton` -> `org.cibseven` and `Operaton` -> `Camunda`) in CIB seven.")
    w("Code that uses them has to be rewritten by hand.")
    w("")
    by_module = defaultdict(list)
    for jt, candidates in result["operaton_only"]:
        by_module["%s:%s" % (jt.module.group_id, jt.module.artifact_id)].append((jt, candidates))
    for module in sorted(by_module):
        w("### `%s`" % module)
        w("")
        for jt, candidates in by_module[module]:
            hint = ""
            if candidates:
                hint = " (same simple name in CIB seven: %s)" % ", ".join("`%s`" % c for c in candidates)
            w("- `%s`%s" % (jt.fqn, hint))
        w("")

    w("## d) Methods renamed back to their CIB seven name")
    w("")
    w("Operaton renamed these methods and still has the old name, deprecated; CIB seven only has the old name.")
    w("The recipe renames calls back (step d).")
    w("")
    w("| Operaton type | Operaton method | CIB seven method |")
    w("|---|---|---|")
    for jt, new, arity, old in result["alias_renames"]:
        args = "" if arity == 0 else "%d parameter%s" % (arity, "" if arity == 1 else "s")
        w("| `%s` | `%s(%s)` | `%s(%s)` |" % (jt.fqn, new, args, old, args))
    w("")

    w("## Methods without a counterpart")
    w("")
    w("Methods declared by public API types (outside `impl` packages) that exist in both products, but that")
    w("have no method of the same name (after `Operaton` -> `Camunda`) and the same number of parameters in the")
    w("CIB seven type. Code that calls them has to be changed by hand.")
    w("")
    w("| Operaton type | Method | Parameters |")
    w("|---|---|---|")
    for jt, missing in result["method_gaps"]:
        for method, arity in missing:
            w("| `%s` | `%s` | %d |" % (jt.fqn, method, arity))
    w("")

    w("## g) Service loader (SPI) files")
    w("")
    for name, target in result["spi"]:
        w("- `META-INF/services/%s` -> `%s`" % (name, target))
    w("")
    w("Not renamed:")
    w("")
    for name, reason in result["unmapped_spi"]:
        w("- `META-INF/services/%s`: %s" % (name, reason))
    w("")
    return "\n".join(out)


def main(argv=None):
    here = os.path.dirname(os.path.abspath(__file__))
    repo = os.path.dirname(here)
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--operaton", required=True, help="Operaton source tree (e.g. tag v2.2.2)")
    parser.add_argument("--cibseven", required=True, help="CIB seven source tree (e.g. tag v3.0.0)")
    parser.add_argument("--version", help="CIB seven version to migrate to (default: version of the CIB seven tree)")
    parser.add_argument("--output", default=os.path.join(repo, "replace-operaton-with-cibseven.yml"))
    parser.add_argument("--report", default=os.path.join(here, "mapping-report.md"))
    args = parser.parse_args(argv)

    def tree_version(root, expected_group):
        project = ET.parse(os.path.join(root, "pom.xml")).getroot()
        parent = project.find("m:parent", POM_NS)
        return _text(project, "version") or _text(parent, "version")

    operaton_version = tree_version(args.operaton, "org.operaton.bpm")
    cibseven_version = tree_version(args.cibseven, "org.cibseven.bpm")
    version = args.version or cibseven_version

    result = analyse(args.operaton, args.cibseven)
    yaml_text = generate_yaml(result, version, operaton_version, cibseven_version)
    with open(args.output, "w", encoding="utf-8") as fh:
        fh.write(yaml_text)
    with open(args.report, "w", encoding="utf-8") as fh:
        fh.write(generate_report(result, version, operaton_version, cibseven_version, yaml_text))

    print("Operaton %s -> CIB seven %s" % (operaton_version, version))
    print("  coordinates : %d modules (x2 recipes), %d not mapped" % (len(result["modules"]), len(result["unmapped_modules"])))
    print("  constants   : %d, %d not mapped" % (len(result["constants"]), len(result["unmapped_constants"])))
    print("  methods     : %d, %d not mapped" % (len(result["methods"]), len(result["unmapped_methods"])))
    print("  types       : %d, %d not mapped" % (len(result["types"]), len(result["unmapped_types"])))
    print("  subpackages : %d" % len(result["subpackages"]))
    print("  SPI files   : %d, %d not renamed" % (len(result["spi"]), len(result["unmapped_spi"])))
    print("  Operaton-only public types: %d" % len(result["operaton_only"]))
    print("wrote %s" % args.output)
    print("wrote %s" % args.report)


if __name__ == "__main__":
    sys.exit(main())
