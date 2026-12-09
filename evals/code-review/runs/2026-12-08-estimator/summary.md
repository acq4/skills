# Estimator eval

Run `wf_fb197a5a-c66`: each config estimated Difficulty/Effort for the 39 PR 652 concerns (ratings stripped), with the risk lookup available. Scored against the human ratings; bias = mean(predicted − human). No duplicate ids in any estimates file.

| config | diff. MAE | diff. bias | pairs | effort MAE | effort bias | pairs | output tok | input tok | config ok |
|---|---|---|---|---|---|---|---|---|---|
Each cell is one run.

| sonnet-medium | 1.13 | -0.46 | 39 | 1.05 | -0.54 | 59 | 2518 | 264385 | yes |
| sonnet-high | 1.10 | -0.85 | 39 | 1.02 | -0.68 | 59 | 2803 | 285127 | yes |
| opus-medium | 1.38 | -0.67 | 39 | 1.31 | -1.03 | 59 | 4424 | 348220 | yes |
| opus-high | 1.26 | -0.90 | 39 | 1.32 | -1.05 | 59 | 5863 | 592987 | yes |
| opus-xhigh | 1.21 | -0.79 | 39 | 1.24 | -0.93 | 59 | 18397 | 1183548 | yes |
