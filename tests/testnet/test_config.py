"""Incomplete configuration, wrong network, RPC validation, private settings
outside the repository (R1, P0-03)."""

import os
import unittest

from _support import INFRA, TempRepo

from mandate_testnet.config import (
    TESTNET_PASSPHRASE,
    ensure_private_dir,
    load_network_config,
    parse_env_file,
    state_dir_problems,
)
from mandate_testnet.errors import ConfigError


class CommittedConfig(unittest.TestCase):
    def test_committed_network_config_is_valid_testnet(self):
        cfg = load_network_config(INFRA / "network.testnet.json", environ={"HOME": "/nonexistent-home"})
        self.assertEqual(cfg.passphrase, TESTNET_PASSPHRASE)
        self.assertEqual(cfg.rpc_host, "soroban-testnet.stellar.org")
        self.assertTrue(cfg.rpc_reviewed)
        self.assertFalse(cfg.allow_network_writes)
        self.assertIsNone(cfg.rpc_header)
        self.assertEqual(str(cfg.private_dir), "/nonexistent-home/.config/stellar-mandate/testnet")
        self.assertEqual(cfg.stellar_config_dir.name, "stellar")
        self.assertNotIn("nonexistent-home", str(cfg.public_view()), "public view must not reveal private paths")

    def test_committed_config_has_no_in_repo_secret_locations(self):
        import json

        data = json.loads((INFRA / "network.testnet.json").read_text())
        self.assertNotIn("stellar_config_dir", data)
        self.assertNotIn("state_dir", data)
        self.assertFalse((INFRA / ".stellar").exists())
        self.assertFalse((INFRA / ".env.testnet").exists())


class Incomplete(TempRepo):
    def test_missing_keys_are_all_listed(self):
        data = self.network_json()
        del data["rpc_url"]
        data["network_passphrase"] = ""
        self.write_network(data)
        with self.assertRaises(ConfigError) as ctx:
            self.cfg()
        self.assertIn("rpc_url", str(ctx.exception))
        self.assertIn("network_passphrase", str(ctx.exception))

    def test_missing_file(self):
        self.network_path.unlink()
        with self.assertRaises(ConfigError):
            self.cfg()

    def test_invalid_json(self):
        self.network_path.write_text("{not json")
        with self.assertRaises(ConfigError):
            self.cfg()

    def test_missing_explorer_template(self):
        data = self.network_json()
        del data["explorer"]["tx"]
        self.write_network(data)
        with self.assertRaisesRegex(ConfigError, "explorer.tx missing"):
            self.cfg()

    def test_legacy_in_repo_keys_refused(self):
        data = self.network_json()
        data["stellar_config_dir"] = "infra/testnet/.stellar"
        self.write_network(data)
        with self.assertRaisesRegex(ConfigError, "no longer accepted"):
            self.cfg()


class WrongNetwork(TempRepo):
    def _expect(self, mutate, pattern):
        data = self.network_json()
        mutate(data)
        self.write_network(data)
        with self.assertRaisesRegex(ConfigError, pattern):
            self.cfg()

    def test_mainnet_passphrase_refused(self):
        self._expect(lambda d: d.update(network_passphrase="Public Global Stellar Network ; September 2015"), "mainnet")

    def test_futurenet_passphrase_refused(self):
        self._expect(lambda d: d.update(network_passphrase="Test SDF Future Network ; October 2022"), "futurenet")

    def test_near_miss_passphrase_refused(self):
        self._expect(lambda d: d.update(network_passphrase="Test SDF Network ; September 2016"), "does not match")

    def test_network_name_must_be_testnet(self):
        self._expect(lambda d: d.update(name="mainnet"), "name must be 'testnet'")

    def test_plain_http_rpc_refused(self):
        self._expect(lambda d: d.update(rpc_url="http://soroban-testnet.stellar.org"), "https")

    def test_rpc_with_credentials_refused(self):
        self._expect(lambda d: d.update(rpc_url="https://user:pw@soroban-testnet.stellar.org"), "credentials")

    def test_rpc_with_query_token_refused(self):
        self._expect(lambda d: d.update(rpc_url="https://soroban-testnet.stellar.org/?apikey=x"), "query")

    def test_rpc_host_not_allow_listed(self):
        self._expect(lambda d: d.update(rpc_url="https://rpc.example.org"), "allow-list")

    def test_mainnet_explorer_refused(self):
        self._expect(
            lambda d: d["explorer"].update(tx="https://stellar.expert/explorer/public/tx/{hash}"), "testnet explorer"
        )


class PrivateDirectory(TempRepo):
    def test_private_dir_inside_repository_refused(self):
        with self.assertRaisesRegex(ConfigError, "outside the repository"):
            self.cfg(private_dir=self.root / "infra" / "testnet" / ".private")

    def test_private_dir_containing_repository_refused(self):
        with self.assertRaisesRegex(ConfigError, "outside the repository"):
            self.cfg(private_dir=self.tmp)

    def test_private_dir_inside_any_git_worktree_refused(self):
        other = self.tmp / "other-worktree"
        (other / ".git").mkdir(parents=True)
        with self.assertRaisesRegex(ConfigError, "git working tree"):
            self.cfg(private_dir=other / "secrets")

    def test_symlink_into_repository_is_resolved_and_refused(self):
        target = self.root / "hidden"
        target.mkdir()
        link = self.tmp / "innocent"
        link.symlink_to(target)
        with self.assertRaisesRegex(ConfigError, "outside the repository"):
            self.cfg(private_dir=link)

    def test_global_stellar_config_refused(self):
        with self.assertRaisesRegex(ConfigError, "global Stellar"):
            self.cfg(private_dir=self.home / ".config" / "stellar" / "mt7")

    def test_relative_private_dir_refused(self):
        with self.assertRaisesRegex(ConfigError, "absolute"):
            self.cfg(private_dir="relative/dir")

    def test_home_expansion_and_process_override(self):
        cfg = load_network_config(self.network_path, self.root, environ={"HOME": str(self.home)})
        self.assertEqual(cfg.private_dir, (self.home / ".config/stellar-mandate/testnet").resolve())
        cfg = load_network_config(self.network_path, self.root,
                                  environ={"HOME": str(self.home), "MT7_PRIVATE_DIR": str(self.private)})
        self.assertEqual(cfg.private_dir, self.private.resolve())
        self.assertFalse(self.private.exists(), "loading the config must never create the private directory")

    def test_loose_directory_permissions_refused(self):
        self.make_private(mode=0o755)
        with self.assertRaisesRegex(ConfigError, "permissions too open"):
            self.cfg()

    def test_loose_env_file_permissions_refused(self):
        self.make_private(env_text="MT7_RPC_URL=https://soroban-testnet.stellar.org\n", env_mode=0o644)
        with self.assertRaisesRegex(ConfigError, "permissions too open"):
            self.cfg()

    def test_symlinked_env_file_refused(self):
        self.make_private()
        real = self.tmp / "elsewhere.env"
        real.write_text("MT7_RPC_URL=https://soroban-testnet.stellar.org\n")
        (self.private / "env").symlink_to(real)
        with self.assertRaisesRegex(ConfigError, "symbolic link"):
            self.cfg()

    def test_env_file_read_from_private_dir(self):
        self.make_private(env_text='MT7_RPC_HEADER="X-API-Key: very-secret"\n')
        cfg = self.cfg()
        self.assertEqual(cfg.rpc_header, "X-API-Key: very-secret")
        self.assertNotIn("very-secret", repr(cfg))
        self.assertNotIn("very-secret", str(cfg.public_view()))
        self.assertTrue(cfg.public_view()["rpc_header_configured"])

    def test_ensure_private_dir_creates_owner_only(self):
        path = ensure_private_dir(self.private / "state" / "runs")
        for p in (self.private, self.private / "state", path):
            self.assertEqual(os.stat(p).st_mode & 0o777, 0o700, p)

    def test_state_dir_override_must_be_outside_repository(self):
        self.assertTrue(state_dir_problems(self.root / "target" / "testnet", self.root))
        self.assertFalse(state_dir_problems(self.tmp / "state", self.root))


class LocalOverrides(TempRepo):
    def test_env_file_rejects_non_mt7_keys(self):
        env = self.tmp / "env"
        env.write_text("STELLAR_ACCOUNT=SOMETHING\n")
        with self.assertRaisesRegex(ConfigError, "not an allowed"):
            parse_env_file(env)

    def test_env_file_cannot_unlock_writes_or_relocate(self):
        for key in ("MT7_ALLOW_NETWORK_WRITES=testnet", "MT7_PRIVATE_DIR=/tmp/x"):
            env = self.tmp / "env"
            env.write_text(key + "\n")
            with self.assertRaisesRegex(ConfigError, "process environment only"):
                parse_env_file(env)

    def test_env_file_malformed_line(self):
        env = self.tmp / "env"
        env.write_text("MT7_RPC_URL\n")
        with self.assertRaisesRegex(ConfigError, "KEY=VALUE"):
            parse_env_file(env)

    def test_rpc_override_must_be_allow_listed_and_is_marked_unreviewed(self):
        with self.assertRaisesRegex(ConfigError, "allow-list"):
            self.cfg(environ={"HOME": str(self.home), "MT7_RPC_URL": "https://rpc.example.org"})
        cfg = self.cfg(environ={"HOME": str(self.home), "MT7_RPC_URL": "https://rpc.example.org",
                                "MT7_RPC_EXTRA_ALLOWED_HOSTS": "rpc.example.org"})
        self.assertEqual(cfg.rpc_host, "rpc.example.org")
        self.assertFalse(cfg.rpc_reviewed)

    def test_write_unlock_value_is_exact_and_process_only(self):
        with self.assertRaisesRegex(ConfigError, "exactly 'testnet'"):
            self.cfg(environ={"HOME": str(self.home), "MT7_ALLOW_NETWORK_WRITES": "yes"})
        self.assertTrue(self.cfg(environ={"HOME": str(self.home), "MT7_ALLOW_NETWORK_WRITES": "testnet"}).allow_network_writes)


if __name__ == "__main__":
    unittest.main()
