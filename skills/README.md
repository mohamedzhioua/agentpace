# agentpace plugin

agentpace estimates how long software work will take when coding agents do it. This folder is the agentpace plugin. It holds four skills:

- `agentpace` answers questions about how long agent work will take.
- `pace-estimate` turns a plan into a range, from `/pace-estimate`.
- `pace-log` records your own agent runs on this machine, from `/pace-log`.
- `pace-share` previews the rows you could give to the open dataset, from `/pace-share`.

## What it runs

The skills run the `agentpace` CLI from your PATH. The plugin does not install it. You install it from PyPI:

```
uv tool install agentpace
```

or `pipx install agentpace`. If the CLI is missing, a skill shows the install command and installs nothing.

## What it reads and writes

The CLI reads your local agent history. It keeps timestamps, model ids and counts. It never keeps prompts or code. It keeps what it records under `~/.agentpace`.

`/pace-log` shows an opt-in hook snippet. It never edits your settings itself.

`/pace-share` previews the rows first. It writes a local file only after you say yes. It sends nothing.

## What it sends

Nothing is sent anywhere. The plugin fetches nothing either. No hook, MCP server or script ships in this plugin: it holds the four skills and this README.

## Licence

The code is MIT. The dataset is CC0, in the main repository.

See the [main README](https://github.com/mohamedzhioua/agentpace#readme) for the method, the data and how often the estimates are wrong.
