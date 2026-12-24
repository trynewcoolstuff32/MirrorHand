# Writing rules

For all texts in this repository: README, guides, decisions, comments, commit messages. Readers are people and AI agents.

Checked by `scripts/rules.py`:

- No dash as punctuation. Use a period, a comma or a colon.
- No emojis.
- No sales words such as the ones listed in `SALES_TALK`.
- At most 45 words per sentence. Aim for 20.
- MirrorHand is «source available». Do not call it anything else.

Checked by the reviewer:

- Say what it does, then what it needs, then what can go wrong.
- Numbers instead of adjectives. «1.2 s per tap», not «fast». Say how it was measured.
- Mark what is not tested on a device.
- No lists of three adjectives, no rhetorical questions, no «not just X but Y», no summary at the end that repeats the text.
- Comments explain why, not what.
