# The film of agentpace

This branch holds the short film in the README, so that cloning and installing the tool stays small. The tool is on the [main branch](https://github.com/mohamedzhioua/agentpace).

- `scene.webp`: the film in the README, 24.6 seconds. `scene.mp4`: the same as a video. `scene.jpg`: one frame, for people who turned motion off.
- `source/`: the eight pictures (made with AI, by Codex) with their prompts, `film.html` (camera, light, sand, boats and text), and the scripts that take the frames with Chrome.

Every number in the film comes from [one real job](https://github.com/mohamedzhioua/agentpace/blob/main/docs/example-forecast.json) and from the [backtest](https://github.com/mohamedzhioua/agentpace/blob/main/docs/backtest.md). No number is written by hand: `make_numbers.py` reads them from that file.

To make it again, in `source/`, with Node, Python, ffmpeg and Chrome (set its path in `shoot-one.mjs`):

```bash
python make_numbers.py <a clone of agentpace>
bash shoot.sh 30 24.6 frames
ffmpeg -framerate 30 -i frames/%04d.jpg -vf "fps=12,scale=960:-1:flags=lanczos" -c:v libwebp_anim -quality 52 -loop 0 scene.webp
ffmpeg -framerate 30 -i frames/%04d.jpg -c:v libx264 -pix_fmt yuv420p -crf 20 -movflags +faststart scene.mp4
```

License: [MIT](https://github.com/mohamedzhioua/agentpace/blob/main/LICENSE), like the code.
