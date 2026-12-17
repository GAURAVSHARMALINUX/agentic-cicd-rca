"""Generate the synthetic evaluation runs in data/runs/ (deterministic).

ALL CONTENT IS INVENTED. Hostnames use the reserved .invalid TLD or fake *.internal names (to
exercise hostname masking); tokens are random-looking strings that were never valid anywhere.
Each scenario marks its gold cause/symptom lines, so label line numbers are always correct.

Usage: python scripts/make_synthetic_runs.py [--out data/runs]
"""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

Line = str | tuple[str, str]  # plain text, or (role, text) for gold evidence

MIRROR = "http://pkg-mirror.build.internal/ubuntu"


def preamble(job: str, agent: str = "agent-linux-07") -> list[Line]:
    out: list[Line] = [
        "##[section]Starting: Initialize job",
        f"Agent name: '{agent}'",
        "Agent machine name: 'build-vm-07'",
        "Current agent version: '4.248.0'",
        "Operating System",
        "Ubuntu 22.04.5 LTS",
        "Runner image: self-hosted",
        f"Job: {job}",
        "Downloading task: Bash (3.247.1)",
        "Downloading task: PublishTestResults (2.244.0)",
        "##[section]Finishing: Initialize job",
        "##[section]Starting: Checkout example-org/widget-lib@main to s",
        "Syncing repository: example-org/widget-lib (Git)",
        "git version 2.43.0",
        "git init /home/vsts/work/1/s",
        "git remote add origin https://dev.azure.example.invalid/example-org/widget-lib/_git/widget-lib",
        "git -c http.extraheader=\"AUTHORIZATION: bearer ***\" fetch --force --tags --prune --progress --no-recurse-submodules origin",
        "remote: Azure Repos",
        "remote: Found 812 objects to send. (12 ms)",
        "Receiving objects: 100% (812/812), 1.21 MiB | 9.10 MiB/s, done.",
        "HEAD is now at 1e83e01 Merge PR 4411: update build docs",
        "##[section]Finishing: Checkout example-org/widget-lib@main to s",
        "##[section]Starting: Restore tooling cache",
    ]
    # Bulk noise, as in real logs: lets Drain show how much it compresses repeated lines.
    for i in range(1, 121):
        out.append(f"Restored cache entry {i:03d}/120 key=tool-{(i * 7919) % 100003:05x} size={(i * 37) % 900 + 12} KB")
    for i in range(1, 61):
        out.append(f"Collecting widget-dep-{i:02d}==1.{i % 9}.{i % 4} (from -r requirements-ci.txt (line {i}))")
        out.append(f"  Using cached widget_dep_{i:02d}-1.{i % 9}.{i % 4}-py3-none-any.whl ({(i * 13) % 400 + 20} kB)")
    out += ["Successfully installed 60 packages", "##[section]Finishing: Restore tooling cache"]
    return out


def apt_update(n: int = 14) -> list[Line]:
    suites = ["jammy", "jammy-updates", "jammy-security"]
    out: list[Line] = ["##[section]Starting: Install build deps", "sudo apt-get update"]
    for i in range(1, n + 1):
        s = suites[i % 3]
        out.append(f"Get:{i} {MIRROR} {s}/main amd64 Packages [{1200 + 37 * i} kB]")
    out += ["Fetched 18.4 MB in 3s (6123 kB/s)", "Reading package lists..."]
    return out


def apt_install_ok(pkgs: list[str]) -> list[Line]:
    out: list[Line] = [f"sudo apt-get install -y {' '.join(pkgs)}", "Reading package lists...",
                       "Building dependency tree...", "Reading state information..."]
    for i, p in enumerate(pkgs * 4):
        out.append(f"Get:{i + 1} {MIRROR} jammy/main amd64 {p} amd64 1.{i}.0-1 [{80 + i} kB]")
    for p in pkgs * 4:
        out.append(f"Unpacking {p} (1.0.0-1) ...")
    for p in pkgs * 4:
        out.append(f"Setting up {p} (1.0.0-1) ...")
    out += ["Processing triggers for libc-bin (2.35-0ubuntu3.8) ...", "##[section]Finishing: Install build deps"]
    return out


def build_ok(n: int = 25) -> list[Line]:
    out: list[Line] = ["##[section]Starting: Build", "cmake -S . -B build -DCMAKE_BUILD_TYPE=Release",
                       "-- The C compiler identification is GNU 11.4.0", "-- Configuring done", "-- Generating done"]
    for i in range(1, n + 1):
        out.append(f"[{int(i * 100 / n):3d}%] Building C object CMakeFiles/widget.dir/src/mod_{i:02d}.c.o")
    out += ["[100%] Linking C shared library libwidget.so", "[100%] Built target widget", "##[section]Finishing: Build"]
    return out


def pytest_lines(failing: list[Line], n_pass: int = 30) -> list[Line]:
    out: list[Line] = ["##[section]Starting: Unit tests", "python -m pytest -q --junitxml=test-results.xml",
                       "============================= test session starts =============================="]
    for i in range(n_pass):
        out.append(f"tests/test_mod_{i:02d}.py::test_case_{i} PASSED")
    out += failing
    return out


def tail(code: int, step: str) -> list[Line]:
    return [("symptom", f"##[error]Bash exited with code '{code}'."), f"##[section]Finishing: {step}",
            "##[section]Starting: Finalize Job", "Cleaning up task key", "##[section]Finishing: Finalize Job"]


# --------------------------------------------------------------------------- scenarios
def scenarios() -> list[dict[str, Any]]:
    S: list[dict[str, Any]] = []
    healthy_agent = {"name": "agent-linux-07", "disk_free_gb": 41.2, "disk_total_gb": 80, "mem_free_mb": 9120,
                     "dns_ok": True, "proxy_ok": True, "uptime_h": 72, "recent_events": []}
    mirror_ok = {"url": MIRROR, "reachable_from_reference_agent": True, "http_status": 200, "auth_status": "ok",
                 "sync_in_progress": False, "index_last_sync_utc": "2026-11-02T03:00:00Z", "packages": {}}

    # 1 DEPENDENCY: mirror mid-sync -> Hash Sum mismatch
    S.append(dict(
        run_id="SYN-0001", job="build_linux", category="DEPENDENCY", subcategory="index_stale_or_hash_mismatch",
        minutes=14,
        root_cause="The apt mirror was in the middle of a sync, so its Packages index and pool disagreed and "
                   "libfoo-dev failed with a Hash Sum mismatch during apt-get install.",
        fix="Wait for the mirror sync to finish (or pin the job to the last consistent mirror snapshot) and rerun.",
        lines=preamble("build_linux") + apt_update() + [
            "sudo apt-get install -y build-essential libfoo-dev",
            "Reading package lists...", "Building dependency tree...",
            f"Get:1 {MIRROR} jammy/universe amd64 libfoo-dev amd64 1.2-1 [412 kB]",
            ("cause", f"E: Failed to fetch {MIRROR}/pool/universe/libf/libfoo/libfoo-dev_1.2-1_amd64.deb  Hash Sum mismatch"),
            "   Hashes of expected file:",
            "    - SHA256:5b1c0e0f2d0c6a8f3a3c8a1e2f1b4d9e0c7a6b5d4c3b2a1f0e9d8c7b6a5f4e3d",
            "   Hashes of received file:",
            "    - SHA256:0f1e2d3c4b5a69788796a5b4c3d2e1f00f1e2d3c4b5a69788796a5b4c3d2e1f0",
            "E: Unable to fetch some archives, maybe run apt-get update or try with --fix-missing?",
        ] + tail(100, "Install build deps"),
        snapshot={"mirror": {**mirror_ok, "sync_in_progress": True,
                             "packages": {"libfoo-dev": {"present": True, "versions": ["1.2-1"], "pool_checksum_matches_index": False}}},
                  "agent": healthy_agent},
        pipeline="steps:\n- bash: |\n    sudo apt-get update\n    sudo apt-get install -y build-essential libfoo-dev\n  displayName: Install build deps\n",
        diff="diff --git a/docs/BUILD.md b/docs/BUILD.md\n@@ -10,3 +10,4 @@\n+Note: run cmake with -G Ninja for faster builds.\n",
    ))

    # 2 DEPENDENCY: package dropped from new mirror snapshot
    S.append(dict(
        run_id="SYN-0002", job="build_linux", category="DEPENDENCY", subcategory="package_missing", minutes=11,
        root_cause="libgrpc-dev is not present in the mirror snapshot used by the agent (dropped in the latest "
                   "snapshot), so apt-get install cannot locate it.",
        fix="Re-add libgrpc-dev to the mirror snapshot or point the job to a snapshot that contains it.",
        lines=preamble("build_linux") + apt_update() + [
            "sudo apt-get install -y build-essential libgrpc-dev",
            "Reading package lists...", "Building dependency tree...", "Reading state information...",
            ("cause", "E: Unable to locate package libgrpc-dev"),
        ] + tail(100, "Install build deps"),
        snapshot={"mirror": {**mirror_ok, "snapshot_id": "2026-11-01", "packages": {"libgrpc-dev": {"present": False,
                  "note": "present in snapshot 2026-10-15, absent in 2026-11-01"}}}, "agent": healthy_agent},
        pipeline="steps:\n- bash: sudo apt-get update && sudo apt-get install -y build-essential libgrpc-dev\n  displayName: Install build deps\n",
        diff="diff --git a/src/rpc.c b/src/rpc.c\n@@ -1,3 +1,4 @@\n+#include <grpc/grpc.h>\n",
    ))

    # 3 AGENT: DNS broken on this agent, mirror fine elsewhere (looks like mirror down)
    S.append(dict(
        run_id="SYN-0003", job="build_linux", category="AGENT", subcategory="network_or_dns", minutes=25,
        root_cause="DNS resolution of the mirror hostname failed on this build agent only; the mirror was "
                   "reachable from other agents, so apt-get update could not fetch any index.",
        fix="Fix the resolver configuration on agent-linux-07 (or take it out of the pool) and rerun.",
        lines=preamble("build_linux", "agent-linux-12") + [
            "##[section]Starting: Install build deps", "sudo apt-get update",
            ("cause", "Err:1 http://pkg-mirror.build.internal/ubuntu jammy InRelease"),
            ("cause", "  Temporary failure resolving 'pkg-mirror.build.internal'"),
            "Err:2 http://pkg-mirror.build.internal/ubuntu jammy-updates InRelease",
            "  Temporary failure resolving 'pkg-mirror.build.internal'",
            "Err:3 http://pkg-mirror.build.internal/ubuntu jammy-security InRelease",
            "  Temporary failure resolving 'pkg-mirror.build.internal'",
            "Reading package lists...",
            f"W: Failed to fetch {MIRROR}/dists/jammy/InRelease  Temporary failure resolving 'pkg-mirror.build.internal'",
            "W: Some index files failed to download. They have been ignored, or old ones used instead.",
            "sudo apt-get install -y build-essential libfoo-dev",
            "E: Unable to locate package libfoo-dev",
        ] + tail(100, "Install build deps"),
        snapshot={"mirror": {**mirror_ok, "packages": {"libfoo-dev": {"present": True, "versions": ["1.2-1"]}}},
                  "agent": {**healthy_agent, "name": "agent-linux-12", "dns_ok": False,
                            "dns_detail": "getent hosts <mirror> -> no answer; /etc/resolv.conf nameserver unreachable",
                            "recent_events": ["2026-11-02T08:40Z netplan apply after image update"]}},
        pipeline="steps:\n- bash: sudo apt-get update && sudo apt-get install -y build-essential libfoo-dev\n  displayName: Install build deps\n",
        diff="diff --git a/src/util.c b/src/util.c\n@@ -20,7 +20,7 @@\n-  return n;\n+  return n > 0 ? n : 0;\n",
    ))

    # 4 AGENT: disk full during docker build
    S.append(dict(
        run_id="SYN-0004", job="docker_image", category="AGENT", subcategory="disk_full", minutes=8,
        root_cause="The build agent ran out of disk space while the Docker image layers were being written.",
        fix="Prune old Docker images/build caches on the agent (or enlarge its disk) and rerun.",
        lines=preamble("docker_image") + ["##[section]Starting: Build image",
              "docker build -t widget-lib:ci -f Dockerfile ."] +
              [f"#{i} [build {i}/9] RUN make -j8 target_{i}" for i in range(1, 9)] + [
              ("cause", "#9 ERROR: failed to copy: write /var/lib/docker/overlay2/7d1c/diff/usr/lib/libwidget.a: no space left on device"),
              "------", " > [build 9/9] RUN make install:", "------",
              "ERROR: failed to solve: failed to register layer: no space left on device",
        ] + tail(1, "Build image"),
        snapshot={"mirror": mirror_ok, "agent": {**healthy_agent, "disk_free_gb": 0.3,
                  "recent_events": ["docker images: 61 dangling images, 54 GB"]}},
        pipeline="steps:\n- task: Docker@2\n  inputs: {command: build, Dockerfile: Dockerfile}\n",
        diff="diff --git a/Dockerfile b/Dockerfile\n@@ -3,1 +3,1 @@\n-RUN make -j4\n+RUN make -j8\n",
    ))

    # 5 CREDENTIALS: mirror token expired (and a token leaked in the log -> masking demo)
    S.append(dict(
        run_id="SYN-0005", job="build_linux", category="CREDENTIALS", subcategory="token_expired", minutes=18,
        root_cause="The access token used by apt for the authenticated mirror has expired, so the mirror "
                   "returned 401 Unauthorized for every index file.",
        fix="Rotate the mirror access token in the variable group / service connection and rerun.",
        lines=preamble("build_linux") + [
            "##[section]Starting: Install build deps",
            "echo \"machine pkg-mirror.build.internal login ci password=s3cr3tPassw0rdX\" | sudo tee /etc/apt/auth.conf.d/ci.conf",
            "curl -sf -H 'Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.c3ludGhldGljLW5vdC1yZWFs.ZmFrZXNpZw' https://10.20.30.40/health",
            "sudo apt-get update",
            ("cause", "Err:1 http://pkg-mirror.build.internal/ubuntu jammy InRelease"),
            ("cause", "  401  Unauthorized [IP: 10.20.30.40 80]"),
            "Err:2 http://pkg-mirror.build.internal/ubuntu jammy-updates InRelease",
            "  401  Unauthorized [IP: 10.20.30.40 80]",
            "Reading package lists...",
            f"E: Failed to fetch {MIRROR}/dists/jammy/InRelease  401  Unauthorized [IP: 10.20.30.40 80]",
            "E: The repository 'http://pkg-mirror.build.internal/ubuntu jammy InRelease' is not signed.",
        ] + tail(100, "Install build deps"),
        snapshot={"mirror": {**mirror_ok, "http_status": 401, "auth_status": "expired",
                             "auth_detail": "token for user 'ci' expired 2026-11-01T00:00Z"}, "agent": healthy_agent},
        pipeline="variables:\n- group: mirror-credentials\nsteps:\n- bash: ./ci/setup-apt-auth.sh\n  env: {MIRROR_TOKEN: $(mirrorToken)}\n",
        diff="diff --git a/README.md b/README.md\n@@ -1 +1 @@\n-# widget\n+# widget-lib\n",
    ))

    # 6 CREDENTIALS: registry push unauthorized
    S.append(dict(
        run_id="SYN-0006", job="publish", category="CREDENTIALS", subcategory="service_connection", minutes=12,
        root_cause="Pushing the image to the container registry failed with 'unauthorized: authentication "
                   "required' because the registry service connection credential is no longer valid.",
        fix="Renew the Docker registry service connection credential and rerun the publish stage.",
        lines=preamble("publish") + build_ok(10) + ["##[section]Starting: Push image",
              "docker push registry.build.internal/widget-lib:1.4.2",
              "The push refers to repository [registry.build.internal/widget-lib]",
              "5f70bf18a086: Preparing", "a3ed95caeb02: Preparing",
              ("cause", "unauthorized: authentication required"),
              "##[error]The process '/usr/bin/docker' failed with exit code 1",
              "##[section]Finishing: Push image"],
        snapshot={"mirror": mirror_ok, "agent": healthy_agent},
        pipeline="steps:\n- task: Docker@2\n  inputs: {command: push, containerRegistry: acr-conn, repository: widget-lib}\n",
        diff="diff --git a/VERSION b/VERSION\n@@ -1 +1 @@\n-1.4.1\n+1.4.2\n",
    ))

    # 7 CONFIG: undefined variable used in a path
    S.append(dict(
        run_id="SYN-0007", job="package", category="CONFIG", subcategory="variable_or_parameter", minutes=10,
        root_cause="The pipeline uses $(buildConfiguration) in the artifact path, but the variable is not "
                   "defined in the pipeline or any linked variable group, so the path does not exist.",
        fix="Define buildConfiguration (e.g. Release) in the pipeline variables or fix the path to use an existing variable.",
        lines=preamble("package") + build_ok(12) + ["##[section]Starting: Publish artifact",
              ("cause", "##[error]Path does not exist: /home/vsts/work/1/s/build/$(buildConfiguration)/out"),
              "##[section]Finishing: Publish artifact"],
        snapshot={"mirror": mirror_ok, "agent": healthy_agent},
        pipeline="variables:\n  buildConfig: Release\nsteps:\n- task: PublishPipelineArtifact@1\n  inputs:\n    targetPath: build/$(buildConfiguration)/out\n    artifact: widget\n",
        diff="diff --git a/azure-pipelines.yml b/azure-pipelines.yml\n@@ -1,2 +1,2 @@\n variables:\n-  buildConfiguration: Release\n+  buildConfig: Release\n",
    ))

    # 8 CONFIG: YAML schema error
    S.append(dict(
        run_id="SYN-0008", job="validate", category="CONFIG", subcategory="yaml_syntax_or_schema", minutes=6,
        root_cause="azure-pipelines.yml is invalid: line 14 uses the key 'step' instead of 'steps', so the "
                   "pipeline could not be expanded.",
        fix="Rename 'step:' to 'steps:' at line 14 of azure-pipelines.yml.",
        lines=["##[section]Starting: Initialize job", "Evaluating pipeline template expressions",
               ("cause", "##[error]/azure-pipelines.yml (Line: 14, Col: 3): Unexpected value 'step'"),
               "##[error]Pipeline expansion failed: template is invalid", "##[section]Finishing: Initialize job"],
        snapshot={"mirror": mirror_ok, "agent": healthy_agent},
        pipeline="trigger: [main]\npool: linux-agents\njobs:\n- job: validate\n  step:\n  - bash: make lint\n",
        diff="diff --git a/azure-pipelines.yml b/azure-pipelines.yml\n@@ -12,3 +12,3 @@\n-  steps:\n+  step:\n",
    ))

    # 9 CODE: compile error after rename
    S.append(dict(
        run_id="SYN-0009", job="build_linux", category="CODE", subcategory="compile_error", minutes=7,
        root_cause="The commit renamed tok_len to token_len in parser.h but src/parser.c still uses tok_len, "
                   "so compilation fails with an undeclared identifier.",
        fix="Update src/parser.c line 142 to use token_len (or keep a compatibility alias).",
        lines=preamble("build_linux") + apt_update(6) + apt_install_ok(["build-essential", "cmake"]) +
              ["##[section]Starting: Build", "cmake -S . -B build", "-- Configuring done",
               "[ 10%] Building C object CMakeFiles/widget.dir/src/lexer.c.o",
               "[ 20%] Building C object CMakeFiles/widget.dir/src/parser.c.o",
               ("cause", "src/parser.c:142:5: error: 'tok_len' undeclared (first use in this function); did you mean 'token_len'?"),
               "  142 |     tok_len = 0;", "      |     ^~~~~~~",
               "make[2]: *** [CMakeFiles/widget.dir/build.make:90: CMakeFiles/widget.dir/src/parser.c.o] Error 1",
               "make: *** [Makefile:91: all] Error 2"] + tail(2, "Build"),
        snapshot={"mirror": mirror_ok, "agent": healthy_agent},
        pipeline="steps:\n- bash: cmake -S . -B build && cmake --build build\n  displayName: Build\n",
        diff="diff --git a/src/parser.h b/src/parser.h\n@@ -8,7 +8,7 @@\n-extern int tok_len;\n+extern int token_len;\n",
    ))

    # 10 CODE: deterministic test failure caused by the commit
    S.append(dict(
        run_id="SYN-0010", job="test", category="CODE", subcategory="test_assertion", minutes=9,
        root_cause="The commit changed parse_semver() to drop a trailing '.0', and test_parse_semver "
                   "(stable on main) now fails its equality assertion.",
        fix="Restore the patch component in parse_semver() or update the test if the new behaviour is intended.",
        lines=preamble("test") + pytest_lines([
            ("cause", "tests/test_version.py::test_parse_semver FAILED"),
            "=================================== FAILURES ===================================",
            "______________________________ test_parse_semver _______________________________",
            "    def test_parse_semver():",
            ">       assert parse_semver('1.2.0') == '1.2.0'",
            ("cause", "E       AssertionError: assert '1.2' == '1.2.0'"),
            "tests/test_version.py:12: AssertionError",
            "FAILED tests/test_version.py::test_parse_semver - AssertionError: assert '1.2' == '1.2.0'",
            "========================= 1 failed, 30 passed in 4.21s ========================="]) + tail(1, "Unit tests"),
        snapshot={"mirror": mirror_ok, "agent": healthy_agent, "tests": {"tests/test_version.py::test_parse_semver": {
            "last_runs": ["pass"] * 20, "known_flaky": False, "touched_by_commit": True}}},
        pipeline="steps:\n- bash: python -m pytest -q\n  displayName: Unit tests\n",
        diff="diff --git a/widget/version.py b/widget/version.py\n@@ -5,4 +5,4 @@ def parse_semver(v):\n-    return v\n+    return v[:-2] if v.endswith('.0') else v\n",
    ))

    # 11 FLAKY: timing-dependent test, unrelated commit
    S.append(dict(
        run_id="SYN-0011", job="test", category="FLAKY", subcategory="timing_or_race", minutes=22,
        root_cause="test_ttl_expiry depends on wall-clock timing and fails intermittently on main "
                   "(4 of the last 20 runs); the commit only changes documentation.",
        fix="Quarantine test_ttl_expiry and make it use a fake clock instead of sleep().",
        lines=preamble("test") + pytest_lines([
            ("cause", "tests/test_cache.py::test_ttl_expiry FAILED"),
            "=================================== FAILURES ===================================",
            "    def test_ttl_expiry():",
            "        c = Cache(ttl=0.05); c.put('k', 1); time.sleep(0.06)",
            ">       assert len(c) == 0",
            ("symptom", "E       AssertionError: expected 0 entries but got 1"),
            "FAILED tests/test_cache.py::test_ttl_expiry - AssertionError: expected 0 entries but got 1",
            "========================= 1 failed, 30 passed in 3.98s ========================="]) + tail(1, "Unit tests"),
        snapshot={"mirror": mirror_ok, "agent": healthy_agent, "tests": {"tests/test_cache.py::test_ttl_expiry": {
            "last_runs": ["pass", "pass", "fail", "pass", "pass", "pass", "fail", "pass", "pass", "pass",
                          "pass", "fail", "pass", "pass", "pass", "pass", "pass", "fail", "pass", "pass"],
            "known_flaky": False, "touched_by_commit": False}}},
        pipeline="steps:\n- bash: python -m pytest -q\n  displayName: Unit tests\n",
        diff="diff --git a/docs/cache.md b/docs/cache.md\n@@ -3,2 +3,3 @@\n+TTL is in seconds.\n",
        confirmation={"method": "known_flaky_history"},
    ))

    # 12 DEPENDENCY: earliest cause hidden by a louder compile error
    S.append(dict(
        run_id="SYN-0012", job="build_linux", category="DEPENDENCY", subcategory="package_missing", minutes=30,
        root_cause="libssl-dev could not be installed (not on the mirror snapshot); the install step has "
                   "continueOnError, so the build continued and failed later on the missing openssl header.",
        fix="Restore libssl-dev on the mirror snapshot; also remove continueOnError from the install step so the real error stops the job.",
        lines=preamble("build_linux") + apt_update(8) + [
            "sudo apt-get install -y build-essential libssl-dev",
            "Reading package lists...", "Building dependency tree...",
            ("cause", "E: Unable to locate package libssl-dev"),
            "##[warning]Bash exited with code '100' (continueOnError: true)",
            "##[section]Finishing: Install build deps",
        ] + ["##[section]Starting: Build", "cmake -S . -B build", "-- Configuring done",
             "[ 15%] Building C object CMakeFiles/widget.dir/src/tls.c.o",
             ("symptom", "src/tls.c:3:10: fatal error: openssl/ssl.h: No such file or directory"),
             "    3 | #include <openssl/ssl.h>", "compilation terminated.",
             "make[2]: *** [CMakeFiles/widget.dir/build.make:76: CMakeFiles/widget.dir/src/tls.c.o] Error 1",
             "make: *** [Makefile:91: all] Error 2"] + tail(2, "Build"),
        snapshot={"mirror": {**mirror_ok, "packages": {"libssl-dev": {"present": False,
                  "note": "absent from snapshot 2026-11-01"}}}, "agent": healthy_agent},
        pipeline="steps:\n- bash: sudo apt-get install -y build-essential libssl-dev\n  displayName: Install build deps\n  continueOnError: true\n- bash: cmake -S . -B build && cmake --build build\n  displayName: Build\n",
        diff="diff --git a/src/tls.c b/src/tls.c\n@@ -1,2 +1,3 @@\n+#include <openssl/ssl.h>\n",
    ))

    # 13 DEPENDENCY: mirror down for everyone
    S.append(dict(
        run_id="SYN-0013", job="build_linux", category="DEPENDENCY", subcategory="mirror_unavailable", minutes=15,
        root_cause="The package mirror was down for all agents (connection timeouts from every agent), so apt-get update failed.",
        fix="Restore the mirror service (or fail over to the secondary mirror) and rerun.",
        lines=preamble("build_linux") + ["##[section]Starting: Install build deps", "sudo apt-get update",
              ("cause", "Err:1 http://pkg-mirror.build.internal/ubuntu jammy InRelease"),
              ("cause", "  Could not connect to pkg-mirror.build.internal:80 (10.20.30.40), connection timed out"),
              "Err:2 http://pkg-mirror.build.internal/ubuntu jammy-updates InRelease",
              "  Unable to connect to pkg-mirror.build.internal:80:",
              f"W: Failed to fetch {MIRROR}/dists/jammy/InRelease  Could not connect to pkg-mirror.build.internal:80 (10.20.30.40), connection timed out",
              "W: Some index files failed to download. They have been ignored, or old ones used instead.",
              "E: Unable to locate package libfoo-dev"] + tail(100, "Install build deps"),
        snapshot={"mirror": {**mirror_ok, "reachable_from_reference_agent": False, "http_status": None,
                             "detail": "TCP connect timeout from 3/3 reference agents"}, "agent": healthy_agent},
        pipeline="steps:\n- bash: sudo apt-get update && sudo apt-get install -y libfoo-dev\n  displayName: Install build deps\n",
        diff="diff --git a/CHANGELOG.md b/CHANGELOG.md\n@@ -1 +1,2 @@\n+- 1.4.3 unreleased\n",
    ))
    return S


def render(sc: dict[str, Any], start: datetime) -> tuple[str, list[dict[str, Any]]]:
    out: list[str] = []
    evidence: list[dict[str, Any]] = []
    t = start
    for i, item in enumerate(sc["lines"], start=1):
        role, text = item if isinstance(item, tuple) else (None, item)
        t += timedelta(milliseconds=137 + (i * 53) % 900)
        out.append(f"{t.strftime('%Y-%m-%dT%H:%M:%S.%f')}0Z {text}")
        if role:
            evidence.append({"line_start": i, "line_end": i, "role": role, "text": text})
    return "\n".join(out) + "\n", evidence


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=Path(__file__).resolve().parents[1] / "data" / "runs")
    args = ap.parse_args()
    base = datetime(2026, 11, 2, 9, 0, 0)
    for k, sc in enumerate(scenarios()):
        d: Path = args.out / sc["run_id"]
        d.mkdir(parents=True, exist_ok=True)
        log, evidence = render(sc, base + timedelta(hours=k))
        (d / "log.txt").write_text(log, encoding="utf-8")
        (d / "pipeline.yml").write_text(sc["pipeline"], encoding="utf-8")
        (d / "commit.diff").write_text(sc["diff"], encoding="utf-8")
        (d / "snapshot.json").write_text(json.dumps({"captured_at": "at failure time (synthetic)", **sc["snapshot"]},
                                                    indent=1), encoding="utf-8")
        meta = {"run_id": sc["run_id"], "source": "synthetic", "project": "example-org/widget-lib",
                "job_name": sc["job"], "agent_os": "ubuntu-22.04", "synthetic": True}
        (d / "meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
        label = {"schema_version": "0.1.0", "run_id": sc["run_id"], "source": "synthetic",
                 "run": {"project": meta["project"], "job_name": sc["job"], "log_sha256": hashlib.sha256(log.encode()).hexdigest(),
                         "log_line_count": log.count("\n")},
                 "category": sc["category"], "subcategory": sc["subcategory"], "root_cause": sc["root_cause"],
                 "suggested_fix": sc["fix"], "evidence": evidence, "confidence": "high",
                 "confirmation": sc.get("confirmation", {"method": "annotator_judgement"}),
                 "annotation": {"annotator_id": "A00", "annotated_at": "2026-12-16T00:00:00+05:30",
                                "minutes_spent": sc["minutes"], "round": "pilot",
                                "notes": "SYNTHETIC scenario; minutes_spent is an invented placeholder."}}
        (d / "label.json").write_text(json.dumps(label, indent=1), encoding="utf-8")
        print(f"wrote {d}  ({log.count(chr(10))} lines, {sc['category']})")


if __name__ == "__main__":
    main()
