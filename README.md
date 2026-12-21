# CLA signatures

This branch records who agreed to the Contributor License Agreement in [CONTRIBUTING.md](https://github.com/trynewcoolstuff32/MirrorHand/blob/main/CONTRIBUTING.md#contributor-license-agreement).

The CLA bot (`.github/workflows/cla.yml` on `main`) adds an entry to `signatures/cla-1.0.json` when someone agrees in a pull request: GitHub user name and user ID, comment ID, time, pull request number and repository ID.

GitHub blocks the event `pull_request_target` in public repositories by default. The bot runs only if an Actions event policy (Settings > Actions > Policies) allows `pull_request_target` and `issue_comment` for `.github/workflows/cla.yml`.

Only the maintainer edits the file by hand, for example to record a co-author or to remove someone who ended the agreement under clause 7. Do not protect this branch, or the bot cannot write to it.
