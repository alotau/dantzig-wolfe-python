# Repository Coverage

[Full report](https://htmlpreview.github.io/?https://github.com/alotau/dantzig-wolfe-python/blob/python-coverage-comment-action-data/htmlcov/index.html)

| Name                                    |    Stmts |     Miss |   Cover |   Missing |
|---------------------------------------- | -------: | -------: | ------: | --------: |
| src/dwsolver/\_\_init\_\_.py            |        5 |        0 |    100% |           |
| src/dwsolver/benchmarks/\_\_init\_\_.py |        6 |        0 |    100% |           |
| src/dwsolver/benchmarks/compare.py      |       88 |        0 |    100% |           |
| src/dwsolver/benchmarks/manifest.py     |      104 |        6 |     94% |65-66, 158-161 |
| src/dwsolver/benchmarks/models.py       |      167 |        0 |    100% |           |
| src/dwsolver/benchmarks/runner.py       |      187 |        7 |     96% |105-106, 109, 111, 115, 187, 315 |
| src/dwsolver/benchmarks/worker.py       |      197 |       20 |     90% |174-177, 206, 227-230, 264-266, 276, 296, 302, 314-315, 320, 322, 341 |
| src/dwsolver/cli.py                     |       55 |        0 |    100% |           |
| src/dwsolver/decomposition.py           |      281 |        8 |     97% |133, 218, 261, 312, 346, 371, 411, 429 |
| src/dwsolver/lp\_parser.py              |      377 |        4 |     99% |204, 410, 490, 518 |
| src/dwsolver/models.py                  |      196 |        0 |    100% |           |
| src/dwsolver/solver.py                  |      226 |        7 |     97% |167-170, 372, 443, 490, 506 |
| src/dwsolver/subproblem.py              |       55 |        0 |    100% |           |
| **TOTAL**                               | **1944** |   **52** | **97%** |           |


## Setup coverage badge

Below are examples of the badges you can use in your main branch `README` file.

### Direct image

[![Coverage badge](https://raw.githubusercontent.com/alotau/dantzig-wolfe-python/python-coverage-comment-action-data/badge.svg)](https://htmlpreview.github.io/?https://github.com/alotau/dantzig-wolfe-python/blob/python-coverage-comment-action-data/htmlcov/index.html)

This is the one to use if your repository is private or if you don't want to customize anything.

### [Shields.io](https://shields.io) Json Endpoint

[![Coverage badge](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/alotau/dantzig-wolfe-python/python-coverage-comment-action-data/endpoint.json)](https://htmlpreview.github.io/?https://github.com/alotau/dantzig-wolfe-python/blob/python-coverage-comment-action-data/htmlcov/index.html)

Using this one will allow you to [customize](https://shields.io/endpoint) the look of your badge.
It won't work with private repositories. It won't be refreshed more than once per five minutes.

### [Shields.io](https://shields.io) Dynamic Badge

[![Coverage badge](https://img.shields.io/badge/dynamic/json?color=brightgreen&label=coverage&query=%24.message&url=https%3A%2F%2Fraw.githubusercontent.com%2Falotau%2Fdantzig-wolfe-python%2Fpython-coverage-comment-action-data%2Fendpoint.json)](https://htmlpreview.github.io/?https://github.com/alotau/dantzig-wolfe-python/blob/python-coverage-comment-action-data/htmlcov/index.html)

This one will always be the same color. It won't work for private repos. I'm not even sure why we included it.

## What is that?

This branch is part of the
[python-coverage-comment-action](https://github.com/marketplace/actions/python-coverage-comment)
GitHub Action. All the files in this branch are automatically generated and may be
overwritten at any moment.