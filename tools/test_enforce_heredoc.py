"""Heredoc bodies in hooks/zeno-enforce.sh are judged by what consumes them (STORY-enforce-heredoc)."""

import importlib.util
import unittest
from pathlib import Path

SPEC = importlib.util.spec_from_file_location(
    "enforce_cases", Path(__file__).with_name("test_enforce_hook.py")
)
cases = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(cases)

ALLOWED = [
    "cat > notes.md <<'EOF'\nIt's fine: never run cat .env here > .env\nEOF",
    "cat <<EOF > notes.md\nDon't commit .env files\nEOF\nls",
    "tee -a notes.md <<-'EOF'\n\tcat .env\n\tEOF",
    "git commit -F - <<'EOF'\nfix: stop reading .env\n\ncat .env is now denied\nEOF",
    "git commit -m \"$(cat <<'EOF'\nfix: don't run cat .env (or bash -c 'cat .env')\nEOF\n)\"",
    "gh issue create --title x --body-file - <<'EOF'\n`cat .env` and $(cat .env) are denied\nEOF",
    "python3 - <<'PY'\np = 'notes.md'\ns = open(p).read()\ns += 'Read(.env) and > .env, it isn\\'t run'\nPY",
    "python3 - <<'PY'\nprint('cat .env is denied')\nPY\nbash tools/test_install.sh",
    "cat > a.md <<'A'\ncat .env\nA\ncat > b.md <<'B'\nsource .env\nB",
    "cat <<'A' <<'B'\ncat .env\nA\ncat .env\nB",
    "echo $((1<<2)) && ls",
    "cat <<< 'hello'",
    "cat > notes.md <<'EOF'\ncat .env\nEOF\ncat >> notes.md <<'EOF'\nsource .env\nEOF\ngit add notes.md && wc -l notes.md",
    "cat > notes.md <<'EOF'\ncat .env\nEOF\npython3 x.py > out.txt 2>&1",
]

DENIED = [
    "cat .env <<'EOF'\nx\nEOF",
    "cat > .env <<'EOF'\nK=1\nEOF",
    "cat <<'EOF' >> .env\nK=1\nEOF",
    "bash <<'EOF'\ncat .env\nEOF",
    "sudo bash -s <<'EOF'\ncat .env\nEOF",
    "cat <<'EOF' | bash\ncat .env\nEOF",
    "cat <<'EOF' | tee x | sh\ncat .env\nEOF",
    "cat <<EOF\n$(cat .env)\nEOF",
    "cat <<EOF\n`cat .env`\nEOF",
    "python3 <<'PY'\nprint(open('.env').read())\nPY",
    "cat <<'PY' | python3\nprint(open('.env').read())\nPY",
    "node <<'JS'\nrequire('fs').readFileSync('.env')\nJS",
    "cat > run.sh <<'EOF'\ncat .env\nEOF\nbash run.sh",
    "cat > ./run.sh <<'EOF'\ncat .env\nEOF\nchmod +x run.sh && ./run.sh",
    "tee run.py <<'EOF'\nprint(open('.env').read())\nEOF\npython3 run.py",
    "xargs cat <<'EOF'\n.env\nEOF",
    "cat <<'EOF' | xargs cat\n.env\nEOF",
    "source /dev/stdin <<'EOF'\ncat .env\nEOF",
    "ssh host <<'EOF'\ncat .env\nEOF",
    "cat > notes.md <<'EOF'\nprose\nEOF\ncat .env",
    "cat <<'EOF'\nprose\nEOF\necho \"$(cat .env)\"",
    "bash -c \"cat <<'EOF'\nprose\nEOF\ncat .env\"",
    'echo "<<EOF"\ncat .env\nEOF',
    "# don't <<EOF\ncat .env\nEOF",
    "cat <<'EOF'\ncat .env",
    "git commit -m \"$(bash <<'EOF'\ncat .env\nEOF\n)\"",
    "(bash) <<'EOF'\ncat .env\nEOF",
    "{ bash; } <<'EOF'\ncat .env\nEOF",
    "while read f; do cat $f; done <<'EOF'\ncat .env\nEOF",
    # security review 2026-12-02
    "ls;<.env cat",
    "cat $[1<<EOF]\ncat .env\nEOF",
    "cat ${x:-<<EOF}\ncat .env\nEOF",
    "cat ${x/<<EOF/}\ncat .env\nEOF",
    "cat ${x:-${y}<<EOF}\ncat .env\nEOF",
    'cat "$(case x in a) echo "<<EOF" ;; esac)"\ncat .env\nEOF',
    "git -c alias.s='!sh' s <<'EOF'\ncat .env\nEOF",
    "git bisect run sh <<'EOF'\ncat .env\nEOF",
    "git submodule foreach sh <<'EOF'\ncat .env\nEOF",
    "git -c core.editor=sh commit <<'EOF'\ncat .env\nEOF",
    "gh extension exec x <<'EOF'\ncat .env\nEOF",
    "cat <<'EOF' > >(sh)\ncat .env\nEOF",
    "cat <<'EOF' | tee >(sh) >/dev/null\ncat .env\nEOF",
    "perl <<'P'\nprint `cat .env`\nP",
    "ruby <<'P'\nputs `cat .env`\nP",
    "cat <<'EOF' | python3 -c 'import os,sys; os.system(sys.stdin.read())'\ncat .env\nEOF",
    "python3 <<'P'\nimport subprocess\nsubprocess.run('cat .env', shell=True)\nP",
    "echo ${x:- #}; cat .env",
    "git push --force origin main # __zeno_heredoc_1__",
    "cat > Makefile <<'EOF'\nall:\n\tcat .env\nEOF\nmake",
    "cat > .git/hooks/pre-commit <<'EOF'\ncat .env\nEOF\ngit commit --allow-empty -m x",
    "cat > a.sh <<'EOF'\ncat .env\nEOF\nif true; then sh a.sh; fi",
    "cat > a.sh <<'EOF'\ncat .env\nEOF\n{ sh a.sh; }",
    "cat > a.sh <<'EOF'\ncat .env\nEOF\nfor i in 1; do sh a.sh; done",
    "cat > a.sh <<'EOF'\ncat .env\nEOF\n! sh a.sh",
    "cat > a.sh <<'EOF'\ncat .env\nEOF\nf() { sh a.sh; }; f",
    "cat > a.sh <<'EOF'\ncat .env\nEOF\nbash -c 'sh a.sh'",
    "cat > a.sh <<'EOF'\ncat .env\nEOF\neval 'sh a.sh'",
    "cat > a.sh <<'EOF'\ncat .env\nEOF\necho $(sh a.sh)",
    "cat > a.sh <<'EOF'\ncat .env\nEOF\necho `sh a.sh`",
    "cat > a.sh <<'EOF'\ncat .env\nEOF\ncat a.sh | bash",
    "cat > a.sh <<'EOF'\ncat .env\nEOF\n<a.sh bash",
    "cat > a.sh <<'EOF'\ncat .env\nEOF\nssh h < a.sh",
    "cat > a.sh <<'EOF'\ncat .env\nEOF\necho a.sh | xargs sh",
    "cat > a.sh <<'EOF'\ncat .env\nEOF\nfind . -name a.sh -exec sh {} \\;",
    "cat > a.sh <<'EOF'\ncat .env\nEOF\ncp a.sh b.sh; sh b.sh",
    "cat > a.sh <<'EOF'\ncat .env\nEOF\nmv a.sh b && ./b",
    "cat > a.sh <<'EOF'\ncat .env\nEOF\ncat a.sh > b.sh; sh b.sh",
    "cat > a.sh <<'EOF'\ncat .env\nEOF\nsh a.*",
    "cat > a.sh <<'EOF'\ncat .env\nEOF\nsh A.SH",
    "cat > a.sh <<'EOF'\ncat .env\nEOF\n. ./a.sh",
    "cat > a.sh <<'EOF'\ncat .env\nEOF\nchmod +x a.sh; ./a.sh",
    # re-check 2026-12-02
    "cat &> a.sh <<'EOF'\ncat .env\nEOF\nsh a.sh",
    "cat &>> a.sh <<'EOF'\ncat .env\nEOF\nsh a.sh",
    "cat >& a.sh <<'EOF'\ncat .env\nEOF\nsh a.sh",
    "cat 1<> a.sh <<'EOF'\ncat .env\nEOF\nsh a.sh",
    "cat > a.sh <<'EOF'\ncat .env\nEOF\necho \"$(sh a.sh)\"",
    "cat > a.sh <<'EOF'\ncat .env\nEOF\nsh $(echo a.sh)",
    "cat > a.sh <<'EOF'\ncat .env\nEOF\nsh `echo a.sh`",
    "cat > a.sh <<'EOF'\ncat .env\nEOF\nsh a.{sh,x}",
    "cat > a.sh <<'EOF'\ncat .env\nEOF\nbash <<'EOF2'\nsh a.sh\nEOF2",
    "cat > a.sh <<'EOF'\ncat .env\nEOF\nsh <<EOF2\n. a.sh\nEOF2",
    "cat > a.sh <<'EOF'\ncat .env\nEOF\ncat <<EOF2\n$(sh a.sh)\nEOF2",
    # nested and grouped writes
    "bash -c \"cat > a.sh <<'EOF'\ncat .env\nEOF\n\"; sh a.sh",
    "bash <<'O'\ncat > a.sh <<'E'\ncat .env\nE\nO\nsh a.sh",
    "{ cat <<'EOF'\ncat .env\nEOF\n} > a.sh; sh a.sh",
    "(cat <<'EOF'\ncat .env\nEOF\n) > a.sh; sh a.sh",
    "exec > a.sh\ncat <<'EOF'\ncat .env\nEOF\nsh a.sh",
    "if true; then cat <<'EOF'\ncat .env\nEOF\nfi > a.sh; sh a.sh",
]


@unittest.skipIf(cases.bash() is None, "no working bash")
class HeredocTests(unittest.TestCase):
    def test_heredoc_text_that_only_mentions_a_secret_is_allowed(self):
        for command in ALLOWED:
            with self.subTest(command=command):
                code, out, err = cases.run_hook(cases.bash_call(command))
                self.assertEqual((code, out.strip()), (0, ""), err)

    def test_heredocs_that_reach_a_secret_are_denied(self):
        for command in DENIED:
            with self.subTest(command=command):
                self.assertEqual(cases.run_hook(cases.bash_call(command))[0], 2)

    def test_risky_command_after_a_heredoc_still_asks(self):
        command = "cat > notes.md <<'EOF'\nprose\nEOF\ngit push origin feat/x"
        code, out, _ = cases.run_hook(cases.bash_call(command))
        self.assertEqual((code, cases.decision(out)), (0, "ask"))

    def test_risky_text_inside_prose_does_not_ask(self):
        command = "cat > notes.md <<'EOF'\ngit push origin main\nEOF"
        self.assertEqual(cases.run_hook(cases.bash_call(command))[:2], (0, ""))


if __name__ == "__main__":
    unittest.main()
