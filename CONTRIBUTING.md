# Contributing to MirrorHand

Thank you for helping. So far there is one test device, an iPhone 14 Plus on iOS 26. So reports from other iPhones, other Windows PCs and other Bluetooth adapters help most, also those that say «it works».

## Reports

Open an issue and include:

- iPhone model and iOS version, Windows version, Bluetooth adapter if known;
- what you did and what happened, with the error code if there was one;
- what the [doctor](docs/DOCTOR.md) says: `.\.venv\Scripts\python.exe -m mirrorhand.doctor --language en`.

Issues are public. Read what you attach first. The output of the doctor can contain names of your networks and programs, and `service.log` the name of your iPhone. Do not attach screenshots or recordings that show private content: messages, notifications, contacts, app names you would rather keep private. Crop or blur them first.

Did an AI do something without asking you, or did it see something that should have been hidden? Describe the page and the button in your own words. [docs/PRIVACY.md](docs/PRIVACY.md) lists what we already know.

Do not write about a security hole in an issue. [SECURITY.md](SECURITY.md) has the way for that.

## Pull requests

1. Keep a pull request small and about one thing.
2. Run `.\check.cmd` before you open it (linter, tests, project rules). Install `requirements-dev.txt` first. It leaves out the window: if you change something in `app/`, run `cargo test` there as well. Everything runs without an iPhone.
3. New code files start with `SPDX-License-Identifier: FSL-1.1-MIT` in a comment.
4. Say in the pull request if large parts were written by an AI tool, and what you have tried on a real iPhone.
5. Agree to the Contributor License Agreement below. When you open a pull request, the CLA bot asks every commit author who has not agreed yet to post this sentence as a normal comment in the pull request, not as a review:

   ```
   I have read the Contributor License Agreement, version 1.0, and I agree to it.
   ```

   This also applies to co-authors and to you, if you open a pull request with commits by other people. The bot records commit authors; the maintainer records everyone else by hand. You agree only once; later pull requests pass without a new comment. Use a commit email address that belongs to your GitHub account, otherwise the bot cannot match your commits to you. Until everyone involved has agreed, the pull request is not merged.

The owner of this repository reviews every pull request and decides whether to merge it.

How the parts fit together and what the rules expect of new code is in [AGENTS.md](AGENTS.md#work-on-the-code), the reasons are in [docs/adr](docs/adr/README.md). Texts follow [docs/WRITING.md](docs/WRITING.md).

The CLA bot stores the GitHub user name and user ID, the comment ID, the time, the pull request number and the repository ID of everyone who agrees in `signatures/cla-1.0.json` on the branch `cla-signatures`. This record is public. After a merge, the bot locks the conversation of the pull request.

## Contributor License Agreement

Version 1.0, 2026-12-22.

This agreement applies to the pull request in which you agree and to every Contribution you submit to this repository after that.

**Parties.** "You" are the person who submits a Contribution. The "Maintainer" is the owner of the GitHub repository `trynewcoolstuff32/MirrorHand` (GitHub user `trynewcoolstuff32`), the Maintainer's legal successors, and anyone the Maintainer later transfers the project to. A "Contribution" is any code, documentation or other material you submit to this repository, for example in a pull request, an issue or a comment, unless you mark it as "not a contribution".

1. **You keep your copyright.** This agreement does not transfer ownership of your Contribution.
2. **License to the Maintainer.** You grant the Maintainer a worldwide, non-exclusive, free of charge, perpetual and irrevocable license to use, copy, modify, create derivative works of, publish, publicly perform and display, distribute, sell and sublicense your Contribution for any purpose, and to license it under FSL-1.1-MIT, the MIT license and any other license, including commercial and proprietary licenses.
3. **Patents.** If you hold patents that your Contribution would infringe, you grant the Maintainer and everyone who receives the project a worldwide, non-exclusive, free of charge, perpetual and irrevocable license under those patents to make, use, sell, offer for sale, import and otherwise distribute your Contribution, alone or combined with the project.
4. **Published versions keep their license.** The project is published under the Functional Source License, Version 1.1, MIT Future License (FSL-1.1-MIT). The Maintainer will not withdraw that license from anyone who complies with it, and each version published under it becomes available under the MIT license two years after its release. The Maintainer may also offer any version, including your Contribution, under other terms, for example in a paid product, may publish later versions only under a different license, and does not have to keep hosting any version.
5. **Your promises.** You confirm that:
   - the Contribution is your own work, or you have the right to submit it under this agreement;
   - if your employer, school or anyone else has rights in your Contribution, they have allowed you to submit it under this agreement, or have given up those rights;
   - your Contribution contains no material from others, unless that material is under a license that allows the uses in clause 2 (for example MIT, BSD-3-Clause or Apache-2.0) and you name it with its license in the pull request. Material under the GPL, LGPL or AGPL is not allowed;
   - you are of legal age where you live, or a parent or guardian agreed to this agreement.
6. **Moral rights.** Where moral rights apply, you agree, as far as the law allows, not to assert them against the Maintainer or anyone who received the Contribution from the Maintainer.
7. **Ending the agreement.** You can stop this agreement from applying to future Contributions by saying so in an issue. Contributions you already submitted stay covered.
8. **No obligation and no warranty.** The Maintainer does not have to merge or use your Contribution. You provide it "as is", without warranty of any kind, and you are not required to provide support for it.

If this text changes, it gets a new version number. Earlier versions stay available in the repository history, for example under the git tag `cla-1.0`.

## Why this agreement exists

The project is free to use under FSL-1.1-MIT, except in competing commercial products. The agreement also allows the Maintainer to use Contributions in paid products, for example an installer with support, and to change the license of later versions. Without it, every contributor would have to be asked separately before such a step.

Third-party components such as UxPlay and the MSYS2 libraries keep their own licenses in every version; see [THIRD_PARTY.md](THIRD_PARTY.md).
