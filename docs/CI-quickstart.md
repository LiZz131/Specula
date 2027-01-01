# Set up Specular CI on GitHub

Specular CI checks each PR, writes the bugs it finds in a PR comment, and sets a **Specular CI** commit status that can block the merge. It runs on your own Linux machine. [Add Specular to CI](Usage.md#add-specular-to-ci) describes every option.

Creating the model (step 2) and checking a PR each take hours and several US dollars, even for a small project.

## Before you start

You need admin access to a private GitHub repository and a Linux machine that stays on, with:

- the [requirements](Usage.md#requirements) of Specular, [uv](https://docs.astral.sh/uv/getting-started/installation/) and the build tools of your project
- Claude Code or Codex, signed in
- a separate account for CI, without `sudo` or secrets, because code from PRs runs under it

## 1. Install Specular

```bash
git clone -b ci-development https://github.com/specular-org/Specular.git
uv tool install -e ./Specular
specular setup
```

Keep the `Specular` folder: the checks use files from it.

## 2. Create the model

Specular keeps a TLA+ model of your code in a folder outside your project, the CI directory. Clone your project on the machine and create the model once:

```bash
specular run --ci-init --ci-dir=/home/ci/myproject-ci \
  --artifact=/home/ci/myproject --agent=claude-code --model=opus --effort=high \
  "myproject|me/myproject|Go|Raft"
```

The last argument is the name, repository, language and reference paper or design; only the name is required. This step has no cost limit. If it stops, continue it with the command that it prints.

## 3. Add the configuration

On GitHub, under **Settings > Secrets and variables > Actions > Variables**, set `SPECULAR_CI_DIR` to the CI directory, `SPECULAR_AGENT` to `claude-code` or `codex`, and `SPECULAR_MODEL` to the model of the agent, here `opus`.

In your project, copy the two CI files:

```bash
mkdir -p .github/workflows .specular
cp /path/to/Specular/examples/ci/specular-ci.yml .github/workflows/
cp /path/to/Specular/examples/ci/ci.yml .specular/
```

In `.specular/ci.yml`, uncomment `cost_limit_usd` and set your limits. Then push both files to `main`. If your default branch has another name, first replace `main` in both `branches: [main]` lines of the workflow file.

## 4. Connect the machine

Add the machine as a [self-hosted runner](https://docs.github.com/en/actions/how-tos/manage-runners/self-hosted-runners/add-runners) with the label `specular`, under the CI account, and [install it as a service](https://docs.github.com/en/actions/how-tos/manage-runners/self-hosted-runners/configure-the-application). Run its `config.sh` in a shell where `specular` and your agent work, because it remembers the `PATH`.

The push from step 3 now runs. Its summary in the **Actions** tab should say `not run: only ignored paths changed since the current model`: the machine is connected and the configuration is found, at no cost.

## 5. Open a PR

Open a PR that changes code. When the check ends, a comment shows the result and, if the check did not finish, what to do next. [Incremental CI behavior](CI-behavior.md) explains the results.

To block merging, require the status check **Specular CI**, not the job `check`, in the branch protection of `main`.
