# The symbolic world model, and Cerebras

Both are additions of this fork. **Neither has been timed on a real desktop yet.** The unit tests cover the logic with a pretend desktop and a stand-in for the Cerebras server.

## Why

Nearly all of the time of a task goes to calls to the AI model. Cerebras makes each call shorter. The world model makes them fewer.

## The world model (`zerodive/world.py`)

It holds facts of the form *place + action -> effect*, all in symbols that the system reports. No picture and no AI model is involved in learning them.

| Part | What it is |
|---|---|
| Place | The program and kind of window, or the website. Never the title |
| Action | `click button "Save"`, `press ctrl+shift+s`, `open "notepad"` |
| Effect | The place afterwards, and the buttons, fields and menus that were not there before |

It learns from the looks at the screen that ZeroDive takes anyway, so learning costs no extra reading. When an action has another effect than before, the newest one counts.

**Hints.** Before a plan, the model gets the known effects that fit the request, and one step beyond them. Knowing that ctrl+shift+s brings the field "File name" and the button "Save", it can write the whole plan at once instead of looking in between.

**Routines.** A request that one single plan has done, with proof, is done again without the model. This happens only when all of this is true:

- the answer holds no number that was not in the request: "it is 56" was read somewhere, so the model does that each time
- the words are the same, and mean the same each time (not "close it", "the next one", or a question)
- it starts in the same place, or by opening an app
- before each click, typing or shortcut, the control has the same name and state as then, and a field that was empty is empty
- each step works, nothing unexpected comes up, and the end is proven again

At the first difference the model takes over from there, and the routine is forgotten. The same goes when you say that it was wrong. Steps that ask for permission are never in a routine. The same words again within five minutes count as "that did not work", as in the original, so then the model is asked. A new chat ends that.

**What it does not do.** It does not plan by itself, it does not predict anything it has not seen, and it never replaces a check. In apps that report no controls, such as games, it learns nothing.

```
python -m zerodive world           what it has learned
python -m zerodive world forget    delete it
ZERODIVE_WORLD=off                 in .env: do without
```

[What it keeps on your PC](safety.md#safety-and-privacy)

## Cerebras

Put `CEREBRAS_API_KEY=` in `.env`. It is then used before the other providers. To choose another model: `ZERODIVE_MODEL=cerebras:gpt-oss-120b`, or right-click the bar.

| Model | Pictures | Without thinking | Tokens per second, says Cerebras |
|---|---|---|---:|
| `qwen-3.8-27b` (default) | yes | yes | 1,850 |
| `gpt-oss-120b` | no | no, "low" at least | 3,000 |
| `inkling-2-small` (preview) | yes | yes | 1,500 |

The free trial takes 2 pictures per request and 64,000 tokens, so ZeroDive sends fewer old screenshots there and shortens a long chat sooner.

## Measure it

This opens Calculator and uses the real mouse, so leave the PC alone meanwhile:

```
python -m zerodive doctor
python bench/world_bench.py
```

It does the same tasks without the world model, and then with an empty one that fills up. Each run is a new chat, and Calculator's own display says whether it worked.
