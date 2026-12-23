"""Static checks that run without Lima or agy."""

import json
import os
import re
import subprocess
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = ("scripts/agy-delegate", "scripts/agy-sandbox")


def run(*args):
    return subprocess.run(args, cwd=REPO, capture_output=True, text=True)


class Scripts(unittest.TestCase):
    def test_bash_syntax(self):
        for s in (*SCRIPTS, "scripts/lib/run-job", "scripts/lib/manage-vm", "scripts/lib/backend-lima.sh"):
            self.assertEqual(run("bash", "-n", s).returncode, 0, s)

    def test_usage_exits_2(self):
        for s in SCRIPTS:
            r = run(s)
            self.assertEqual(r.returncode, 2, s)
            self.assertIn("agy-", r.stdout)

    def test_delegate_rejects_bad_model_and_timeout(self):
        self.assertEqual(run("scripts/agy-delegate", ".", "x", "--model", "a;rm -rf /").returncode, 2)
        self.assertEqual(run("scripts/agy-delegate", ".", "x", "--timeout", "10;id").returncode, 2)


class Sandbox(unittest.TestCase):
    yaml = open(os.path.join(REPO, "vm/agy-sandbox.yaml")).read()

    def test_no_host_mounts_or_forwarding(self):
        self.assertRegex(self.yaml, r"(?m)^mounts: \[\]$")
        self.assertIn("forwardAgent: false", self.yaml)
        self.assertIn("loadDotSSHPubKeys: false", self.yaml)

    def test_allowlist_is_google_api_hosts_only(self):
        block = self.yaml.split("cat > /etc/tinyproxy/allow <<'A'")[1].split("\n    A\n")[0]
        hosts = [h.strip() for h in block.strip().splitlines()]
        self.assertTrue(hosts)
        for h in hosts:
            self.assertRegex(h, r"^\^.*\\\.googleapis\\\.com\$$", h)

    def test_proxy_denies_by_default_and_worker_reaches_proxy_only(self):
        self.assertIn("FilterDefaultDeny Yes", self.yaml)
        self.assertIn("iptables -A AGY -j REJECT", self.yaml)
        self.assertIn("ip6tables -A OUTPUT -m owner --uid-owner worker -j REJECT", self.yaml)


class Manifests(unittest.TestCase):
    def test_json_parses(self):
        for root, _, files in os.walk(REPO):
            if "/.git" in root:
                continue
            for f in files:
                if f.endswith(".json"):
                    json.load(open(os.path.join(root, f)))

    def test_consistency(self):
        r = run("python3", "tools/check_consistency.py")
        self.assertEqual(r.returncode, 0, r.stdout)


if __name__ == "__main__":
    unittest.main()
