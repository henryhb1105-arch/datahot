#!/bin/bash
# Installed outside the runner application; executes before actions/checkout.
set -eu
if [ "${GITHUB_REPOSITORY:-}" != "henryhb1105-arch/datahot" ]; then
  echo '::error::This dedicated audio runner only accepts the DataHot repository.'
  exit 78
fi
hook_dir="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
if [ "$(uname -s)" != Darwin ]; then
  echo '::error::The dedicated audio runner requires the reviewed macOS resource probes.'
  exit 78
fi
# -I -S prevents host sitecustomize/model imports. No checkout is needed.
set +e
/usr/bin/python3 -I -S "$hook_dir/tts_resources.py" preflight \
  "$HOME" "${RUNNER_WORKSPACE:-$HOME/.datahot-tts/runner/_work}" \
  "$HOME/.datahot-tts/cache/source-v2" "${TMPDIR:-/tmp}"
result=$?
if [ "$result" -ne 0 ]; then
  echo '::warning::Audio deferred by host admission; checkout and generation did not start. GitHub marks a rejected pre-job hook as failed, not completed.'
fi
exit "$result"
