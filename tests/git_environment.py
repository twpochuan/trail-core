"""Keep Git tests independent of the invoking hook or checkout."""
import os
import subprocess


def isolate_git(git):
    names = subprocess.check_output([git, "rev-parse", "--local-env-vars"], text=True)
    for name in names.splitlines():
        os.environ.pop(name, None)
    os.environ.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
