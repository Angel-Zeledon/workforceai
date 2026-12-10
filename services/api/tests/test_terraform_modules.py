"""Static checks of the Terraform modules under infra/terraform.

Pure Python: no terraform binary, no network, no new dependency. The HCL is
read with a small scanner (comments and string literals are understood well
enough to match braces). It cannot replace `terraform validate`; it catches
structural mistakes and unsafe defaults early.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
TF = REPO / "infra" / "terraform"

MODULES = [
    TF / "modules" / "aws-eks",
    TF / "modules" / "single-vm",
    TF / "modules" / "single-vm" / "aws",
    TF / "modules" / "gcp-gke",
    TF / "modules" / "azure-aks",
]
EXAMPLES = [
    TF / "examples" / "aws-eks-production",
    TF / "examples" / "gcp-gke-production",
    TF / "examples" / "azure-aks-production",
    TF / "examples" / "single-vm-aws",
]
SITE_DOCS = REPO / "apps" / "site" / "content" / "docs"


def _ids(paths: list[Path]) -> list[str]:
    return [str(p.relative_to(TF)).replace("\\", "/") for p in paths]


# --------------------------------------------------------------------------
# tiny HCL helpers
# --------------------------------------------------------------------------


def strip_comments(text: str) -> str:
    """Remove #, // and /* */ comments, leaving string literals untouched."""
    out: list[str] = []
    i, n = 0, len(text)
    in_str = False
    while i < n:
        c = text[i]
        if in_str:
            out.append(c)
            if c == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if c == '"':
                in_str = False
            i += 1
            continue
        if c == '"':
            in_str = True
            out.append(c)
            i += 1
        elif c == "#" or text.startswith("//", i):
            while i < n and text[i] != "\n":
                i += 1
        elif text.startswith("/*", i):
            end = text.find("*/", i + 2)
            i = n if end == -1 else end + 2
        else:
            out.append(c)
            i += 1
    return "".join(out)


def match_brace(text: str, open_idx: int) -> int:
    """Index of the brace closing the one at open_idx (strings are skipped)."""
    depth = 0
    i, n = open_idx, len(text)
    in_str = False
    while i < n:
        c = text[i]
        if in_str:
            if c == "\\":
                i += 2
                continue
            if c == '"':
                in_str = False
        elif c == '"':
            in_str = True
        elif c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    raise AssertionError("unbalanced braces")


def blocks(text: str, kind: str, labels: int = 1) -> list[tuple[tuple[str, ...], str]]:
    """Top-level-or-nested blocks `kind "a" "b" { body }` -> [(labels, body)]."""
    label_re = r'\s+"([^"]+)"' * labels
    out = []
    for m in re.finditer(rf"(?m)^\s*{kind}{label_re}\s*\{{", text):
        open_idx = m.end() - 1
        close = match_brace(text, open_idx)
        out.append((tuple(m.groups()), text[open_idx + 1 : close]))
    return out


def module_text(d: Path) -> str:
    return "\n".join(strip_comments(p.read_text(encoding="utf-8")) for p in sorted(d.glob("*.tf")))


def attr(body: str, name: str) -> str | None:
    m = re.search(rf"(?m)^\s*{name}\s*=\s*(.+?)\s*$", body)
    return m.group(1) if m else None


def variables(d: Path) -> dict[str, str]:
    return {labels[0]: body for labels, body in blocks(module_text(d), "variable")}


# --------------------------------------------------------------------------
# structure
# --------------------------------------------------------------------------


@pytest.mark.parametrize("d", MODULES, ids=_ids(MODULES))
def test_module_has_required_files(d: Path) -> None:
    for name in ("versions.tf", "variables.tf", "outputs.tf", "README.md"):
        assert (d / name).is_file(), f"{d} is missing {name}"


@pytest.mark.parametrize("d", MODULES, ids=_ids(MODULES))
def test_variables_have_description_and_type(d: Path) -> None:
    vs = variables(d)
    assert vs, f"{d} declares no variables"
    for name, body in vs.items():
        assert re.search(r'(?m)^\s*description\s*=\s*"[^"]+"', body), f"variable {name} has no description"
        assert re.search(r"(?m)^\s*type\s*=", body), f"variable {name} has no type"


@pytest.mark.parametrize("d", MODULES + EXAMPLES, ids=_ids(MODULES + EXAMPLES))
def test_used_variables_are_declared(d: Path) -> None:
    text = module_text(d)
    declared = set(variables(d))
    used = set(re.findall(r"\bvar\.([A-Za-z_][A-Za-z0-9_]*)", text))
    assert used <= declared, f"{d}: undeclared variables {sorted(used - declared)}"


@pytest.mark.parametrize("d", MODULES, ids=_ids(MODULES))
def test_declared_variables_are_used(d: Path) -> None:
    text = module_text(d)
    used = set(re.findall(r"\bvar\.([A-Za-z_][A-Za-z0-9_]*)", text))
    # The template renderer passes its variables to templatefile() as var.x too.
    unused = set(variables(d)) - used
    assert not unused, f"{d}: unused variables {sorted(unused)}"


@pytest.mark.parametrize("d", MODULES + EXAMPLES, ids=_ids(MODULES + EXAMPLES))
def test_outputs_have_description(d: Path) -> None:
    outs = blocks(module_text(d), "output")
    if d in MODULES:
        assert outs, f"{d} declares no outputs"
    for labels, body in outs:
        assert re.search(r'(?m)^\s*description\s*=\s*"[^"]+"', body), f"output {labels[0]} has no description"
        assert re.search(r"(?m)^\s*value\s*=", body), f"output {labels[0]} has no value"


@pytest.mark.parametrize("d", MODULES + EXAMPLES, ids=_ids(MODULES + EXAMPLES))
def test_required_version_and_providers_pinned(d: Path) -> None:
    text = module_text(d)
    versions = (d / "versions.tf").read_text(encoding="utf-8") if (d / "versions.tf").exists() else text
    scope = versions if d in MODULES else text
    assert re.search(r'required_version\s*=\s*">=\s*1\.5', scope), f"{d}: required_version >= 1.5 missing"

    used_providers = set(re.findall(r'(?m)^\s*(?:resource|data)\s+"([a-z0-9]+)_', text))
    used_providers.discard("terraform")
    rp = re.search(r"required_providers\s*\{", scope)
    if not used_providers:
        return
    assert rp, f"{d}: uses providers {sorted(used_providers)} but has no required_providers"
    body = scope[rp.end() - 1 : match_brace(scope, rp.end() - 1)]
    for prov in used_providers:
        pm = re.search(rf"(?m)^\s*{prov}\s*=\s*\{{", body)
        assert pm, f"{d}: provider {prov} missing from required_providers"
        pbody = body[pm.end() - 1 : match_brace(body, pm.end() - 1)]
        assert re.search(r'source\s*=\s*"hashicorp/' + prov + '"', pbody)
        assert re.search(r'version\s*=\s*"[^"]*[<>=~][^"]*"', pbody), f"{d}: provider {prov} has no version constraint"


def test_aws_eks_declares_all_expected_providers() -> None:
    text = (TF / "modules" / "aws-eks" / "versions.tf").read_text(encoding="utf-8")
    for prov in ("aws", "random", "helm", "kubernetes", "tls"):
        assert re.search(rf"(?m)^\s*{prov}\s*=\s*\{{", text), prov


# --------------------------------------------------------------------------
# security properties
# --------------------------------------------------------------------------

SECRET_PATTERNS = [
    (re.compile(r'(?mi)^\s*(?:master_)?password\s*=\s*"[^"$%]+"'), "hard-coded password"),
    (re.compile(r"AKIA[0-9A-Z]{16}"), "AWS access key id"),
    (re.compile(r'(?mi)^\s*(?:secret_key|secret_access_key|access_key)\s*=\s*"[^"$%]+"'), "hard-coded key"),
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"), "private key"),
]


def _all_text_files() -> list[Path]:
    exts = {".tf", ".tfvars", ".example", ".tftpl", ".md"}
    return [p for p in TF.rglob("*") if p.is_file() and (p.suffix in exts or p.name.endswith(".tfvars.example"))]


def test_no_hard_coded_secrets() -> None:
    files = _all_text_files()
    assert files
    for p in files:
        text = p.read_text(encoding="utf-8")
        for rx, what in SECRET_PATTERNS:
            m = rx.search(text)
            assert not m, f"{p}: {what}: {m.group(0)!r}"


def test_rds_encrypted_and_private() -> None:
    text = module_text(TF / "modules" / "aws-eks")
    dbs = blocks(text, "resource", labels=2)
    dbs = [b for (labels, b) in dbs if labels[0] == "aws_db_instance"]
    assert dbs, "no aws_db_instance"
    for body in dbs:
        assert attr(body, "storage_encrypted") == "true"
        assert attr(body, "publicly_accessible") == "false"
        assert attr(body, "deletion_protection") is not None
        assert attr(body, "backup_retention_period") is not None
        assert attr(body, "multi_az") is not None
        assert "random_password." in (attr(body, "password") or ""), "DB password must be generated"


def test_redis_encrypted() -> None:
    text = module_text(TF / "modules" / "aws-eks")
    groups = [b for (labels, b) in blocks(text, "resource", labels=2) if labels[0] == "aws_elasticache_replication_group"]
    assert groups
    for body in groups:
        assert attr(body, "at_rest_encryption_enabled") == "true"
        assert attr(body, "transit_encryption_enabled") == "true"
        assert attr(body, "auth_token") is not None


def test_s3_bucket_is_locked_down() -> None:
    text = module_text(TF / "modules" / "aws-eks")
    resources = {labels[0]: body for labels, body in blocks(text, "resource", labels=2)}
    assert "aws_s3_bucket" in resources
    pab = resources.get("aws_s3_bucket_public_access_block")
    assert pab is not None, "S3 public access block missing"
    for key in ("block_public_acls", "block_public_policy", "ignore_public_acls", "restrict_public_buckets"):
        assert attr(pab, key) == "true", key
    assert "aws_s3_bucket_versioning" in resources
    assert "aws_s3_bucket_server_side_encryption_configuration" in resources


def test_data_stores_only_reachable_from_node_security_group() -> None:
    text = module_text(TF / "modules" / "aws-eks")
    ingress = [b for (labels, b) in blocks(text, "resource", labels=2) if labels[0] == "aws_vpc_security_group_ingress_rule"]
    assert len(ingress) >= 2
    for body in ingress:
        assert "referenced_security_group_id" in body
        assert "cidr_ipv4" not in body and "cidr_blocks" not in body


def test_irsa_role_is_scoped_to_one_service_account_and_bucket() -> None:
    text = module_text(TF / "modules" / "aws-eks")
    assert "system:serviceaccount:" in text
    assert "sts:AssumeRoleWithWebIdentity" in text
    assert '"*"' not in re.search(r'data "aws_iam_policy_document" "app_s3".*?\n}\n', text, re.S).group(0)


def test_single_vm_ec2_is_hardened() -> None:
    text = module_text(TF / "modules" / "single-vm" / "aws")
    inst = [b for (labels, b) in blocks(text, "resource", labels=2) if labels[0] == "aws_instance"]
    assert inst
    assert re.search(r'http_tokens\s*=\s*"required"', inst[0])
    assert re.search(r"encrypted\s*=\s*true", inst[0])


# --------------------------------------------------------------------------
# examples and module wiring
# --------------------------------------------------------------------------


@pytest.mark.parametrize("d", EXAMPLES, ids=_ids(EXAMPLES))
def test_example_files(d: Path) -> None:
    assert (d / "main.tf").is_file()
    tfvars = d / "terraform.tfvars.example"
    assert tfvars.is_file()
    assert not (d / "terraform.tfvars").exists(), "real tfvars must not be committed"


@pytest.mark.parametrize("d", MODULES + EXAMPLES, ids=_ids(MODULES + EXAMPLES))
def test_module_sources_exist_and_inputs_match(d: Path) -> None:
    text = module_text(d)
    for labels, body in blocks(text, "module"):
        src = re.search(r'source\s*=\s*"([^"]+)"', body)
        assert src, f"module {labels[0]} has no source"
        assert src.group(1).startswith("."), f"module {labels[0]} must use a relative path"
        target = (d / src.group(1)).resolve()
        assert target.is_dir(), f"{d}: module source {src.group(1)} does not exist"
        assert (target / "variables.tf").is_file()
        callee = variables(target)
        # Arguments of the module block are its top-level `name =` lines.
        passed = set(re.findall(r"(?m)^  ([a-z_][a-z0-9_]*)\s*=", body)) - {"source", "version"}
        assert passed <= set(callee), f"{d}: module {labels[0]} passes unknown inputs {sorted(passed - set(callee))}"
        required = {n for n, vb in callee.items() if not re.search(r"(?m)^\s*default\s*=", vb)}
        assert required <= passed, f"{d}: module {labels[0]} misses required inputs {sorted(required - passed)}"


@pytest.mark.parametrize("d", EXAMPLES, ids=_ids(EXAMPLES))
def test_tfvars_example_only_sets_declared_variables(d: Path) -> None:
    declared = set(variables(d))
    text = (d / "terraform.tfvars.example").read_text(encoding="utf-8")
    for line in text.splitlines():
        m = re.match(r"^([a-z_][a-z0-9_]*)\s*=", line)
        if m:
            assert m.group(1) in declared, f"{d}: tfvars sets undeclared variable {m.group(1)}"


# --------------------------------------------------------------------------
# cloud-init templates
# --------------------------------------------------------------------------


def test_cloud_init_template_installs_docker_and_installer() -> None:
    d = TF / "modules" / "single-vm"
    cloud = (d / "cloud-init.yaml.tftpl").read_text(encoding="utf-8")
    boot = (d / "bootstrap.sh.tftpl").read_text(encoding="utf-8")
    assert cloud.startswith("#cloud-config")
    assert "mymlflow-bootstrap.sh" in cloud
    assert "docker" in boot.lower()
    assert "install.sh" in boot
    assert "--from-bundle" in boot, "air-gapped bundle mode missing"
    assert "--non-interactive" in boot
    assert "sha256sum" in boot


def test_template_variables_are_all_passed() -> None:
    d = TF / "modules" / "single-vm"
    main = strip_comments((d / "main.tf").read_text(encoding="utf-8"))
    for tpl in ("bootstrap.sh.tftpl", "cloud-init.yaml.tftpl"):
        text = (d / tpl).read_text(encoding="utf-8")
        used = set(re.findall(r"(?<!\$)\$\{([A-Za-z_][A-Za-z0-9_]*)", text))
        used |= set(re.findall(r"%\{\s*(?:if|for)\s+(?:[a-z_]+,\s*)?(?:[a-z_]+\s+in\s+)?(!?[a-z_]+)", text))
        used = {u.lstrip("!") for u in used} - {"k", "v", "p", "if", "else", "endif", "endfor", "length"}
        call = re.search(rf'templatefile\("\$\{{path\.module\}}/{re.escape(tpl)}",\s*\{{(.*?)\n  \}}\)', main, re.S)
        assert call, f"templatefile call for {tpl} not found"
        passed = set(re.findall(r"(?m)^\s*([a-z_][a-z0-9_]*)\s*=", call.group(1)))
        # `install_mode == "bundle"` style conditions reference passed names too
        assert used <= passed, f"{tpl}: template uses {sorted(used - passed)} which main.tf does not pass"


# --------------------------------------------------------------------------
# documentation
# --------------------------------------------------------------------------


def test_readmes_state_tool_versions() -> None:
    for p in (TF / "README.md", TF / "modules" / "aws-eks" / "README.md", TF / "modules" / "single-vm" / "README.md"):
        t = p.read_text(encoding="utf-8")
        assert "OpenTofu" in t and "1.5" in t, f"{p} must mention Terraform >= 1.5 and OpenTofu"
    top = (TF / "README.md").read_text(encoding="utf-8")
    assert "DynamoDB" in top and "S3" in top


def test_gcp_azure_readmes_say_not_built() -> None:
    for cloud in ("gcp", "azure"):
        t = (TF / cloud / "README.md").read_text(encoding="utf-8")
        assert "Not built yet" in t and "Helm" in t


def test_install_readme_documents_air_gapped_flow() -> None:
    t = (REPO / "infra" / "install" / "README.md").read_text(encoding="utf-8")
    for needle in ("make-bundle.sh", "SHA256SUMS", "--from-bundle", "mlflowctl upgrade", "repository"):
        assert needle in t, needle


@pytest.mark.parametrize("locale", ["en", "es"])
def test_site_docs_page_exists_and_is_registered(locale: str) -> None:
    page = SITE_DOCS / locale / "self-hosting" / "terraform.mdx"
    assert page.is_file()
    text = page.read_text(encoding="utf-8")
    assert text.startswith("---\n")
    for key in ("title:", "description:", "status:", "updated:", "lessons:"):
        assert key in text.split("---")[1]
    low = text.lower()
    assert "pycaret" not in low and "sdk" not in low
    assert "mymlflow" in text
    nav = (REPO / "apps" / "site" / "lib" / "docs" / "nav.ts").read_text(encoding="utf-8")
    assert "'self-hosting/terraform'" in nav
