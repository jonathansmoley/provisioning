# Local encrypted state and plans at rest (ADR 0003 #24).
# enforced = true fails closed if TF_ENCRYPTION is missing, so OpenTofu can
# never silently write plaintext state or plan files. The passphrase and
# key_provider/method blocks are supplied at runtime via TF_ENCRYPTION
# (operator terminal or GitHub secret), never committed to git.
# See docs/tofu-pattern.md.

terraform {
  encryption {
    state {
      enforced = true
    }

    plan {
      enforced = true
    }
  }
}
