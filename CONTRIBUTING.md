# Contributing to bulkrename-cli

Thanks for taking the time to help! Bug reports, questions, documentation fixes
and code are all welcome, and first-time contributors are too.

## Reporting a problem

Open an [issue](https://github.com/Vasilis414/bulkrename-cli/issues) with the command you ran, what you expected, what
happened instead, and your operating system and Python version.

## Working on the code

```sh
git clone https://github.com/Vasilis414/bulkrename-cli.git
cd bulkrename-cli
python -m venv .venv
source .venv/bin/activate    # Windows: .venv\Scripts\activate
python -m pip install -e ".[test]"
python -m pytest
```

Tests only work inside temporary folders. Every change to `engine.py` needs a test
showing that no file can be lost or overwritten.

## Pull requests

- Keep each pull request to one topic, and add a test for changed behaviour.
- Stay compatible with Python 3.9 and avoid new required dependencies.
- For anything large, open an issue first so we can agree on the direction.

Especially useful: reports of surprising renames, and new case styles (see `CASES` in `src/bulkrename_cli/rules.py`).
