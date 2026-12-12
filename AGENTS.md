# 给 AI 代理的说明（Claude Code / Codex / Cursor 等通用）

这是「策略可视化」项目（英文名 visual-stock）：一个 A 股和港股「价值回归」策略的演示看板。用户多半不写代码，会用大白话让你改规则、加数据源、查原因。按下面做。

## 先知道这几件事

- 运行环境：Python 3.11.5+（akshare==1.20.76 的 Requires-Python 硬性要求，安装脚本按此把关），在仓库根目录执行命令。还没安装的，按 `INSTALL-FOR-AI.md` 装。
- 用一键安装装的，依赖在项目里的 `.venv`：下面的 `python` 一律换成 `.venv/bin/python`（Windows：`.venv\Scripts\python.exe -X utf8`，`-X utf8` 让中文输出和读写一律用 UTF-8，否则中文 Windows 上你读到的输出是 GBK 编码，可能是乱码）。Windows 上改这些文件（配置、`tracking/`、`reasons/`）一律存成 UTF-8：用你自己的写文件工具，不要用 PowerShell 5.1 的 `Set-Content` 或 `>`，它们默认存成 GBK 和 UTF-16。用户自己敲命令时，告诉他用 `./avr.sh <命令>`（Windows：`.\avr.bat <命令>`），效果和 `python -m avr <命令>` 一样。
- 入口只有一个：`python -m avr <命令>`。
  - `run` 用真实数据跑（`--sample` 只跑 settings.yaml 里的 20 家典型公司，`--limit 20` 只跑前 20 只，`--symbols 600519 00700` 只跑指定股票）
  - `daily` 每天更新：跑完整股票池并列出今天的跟踪，结果追加进 `data/daily.log`；`--schedule` 设成每个工作日 18:30 自动跑（Mac launchd / Linux crontab / Windows 任务计划程序，`--at 19:00` 改时间），`--unschedule` 取消
  - `snapshot` 装入项目自带的数据快照（`snapshot/data-snapshot.zip`，完整股票池的真实结果）；`--force` 覆盖现有结果
  - `demo` 没网时用虚构数据生成演示结果
  - `track` 列出今天该扫描的跟踪，写进 `tracking/_scan.md`
  - `serve` 打开看板（`--demo` 看演示，`--open` 自动开浏览器）。**一律用默认端口（`config/settings.yaml` 的 `server.port`），不要自己加 `--port` 另开一个**：用户的书签和新手手册写的都是默认地址，多开几个端口他会分不清哪个是最新的。默认端口被占时 `serve` 会自己判断：是同一个项目的看板就直接打开它；是别的看板，请用户关掉那个窗口（或你结束那个进程）再开；只有别的软件占着时才换端口
  - `check` 检查配置、原因卡、跟踪和细筛状态
  - `backtest` 全股票池回测：每一只都按规则回放，结果写进 `data/out/backtest.csv`
  - `probe <代码>` 看某只股票从各数据源取到了什么
- 改完任何东西都跑：`python -m avr check` 和 `python -m pytest -q`（测试要先装 `requirements-dev.txt`）。两个都通过才算改完。
- 一个数只写在一个地方：所有门槛都在 `config/rules.yaml`，数据和运行设置在 `config/settings.yaml`。不要在代码里另写一个门槛数字。

## 看板刷新数据失败了

例：「看板刷新数据失败了，帮我看 data/daily.log 找出原因，直接修好，再刷新一次」（看板上刷新失败时给用户复制的就是这句）。

看板右上角「刷新数据」在后台跑一次 `daily`，失败时自动再试一次，两次都失败才让用户找你。**直接修，不要只报告原因**：
1. 看 `data/daily.log` 最后几行（每次一行，「没跑成：」后面是报错），需要细节再跑一次 `python -m avr run` 看完整输出。
2. 按原因修：网络断了，等网络好了重跑；AKShare 接口变了（报 KeyError、列名不对、返回空表），`pip install -U akshare` 后重跑；某个数据源的 token 过期或额度用完，告诉用户去续，先把它从 `sources` 里挪到 AKShare 后面；缓存文件坏了（读 json 报错），删掉 `data/cache/` 下对应的文件重跑；规则文件写坏了，按报错行修 `config/rules.yaml`。
3. 修完跑一次 `python -m avr run` 确认成功，告诉用户点看板「刷新数据」或刷新页面。
4. 是本项目代码的毛病、你修不了的，如实告诉用户报错原文，建议到 GitHub 提 issue。

## 用户要改规则

例：「把估值门槛改成 20% 分位」「现金流只要求 3 年为正」「网格每跌 10% 加一格」。

1. 改 `config/rules.yaml` 里对应的那一项。每一项上方都有中文注释说明含义。
2. 跑 `python -m avr check`。写错了它会说是哪一项、哪里不对，规则或数据源文件加载不了也会指出来。
3. 跑 `python -m avr run`（有缓存，通常几十秒），告诉用户漏斗里每一步的数量变成了多少。

`avr/config.py` 的 `RULES_SCHEMA` 只规定每一项的类型和取值范围，不放具体数值。新增一项参数时，要同时在 YAML 里加这一项、在 `RULES_SCHEMA` 里加它的类型。

规则文件按一套策略的五部分排：一、选股（`pipeline`、各关参数、`ranking`）；二、买入（`buy`：`entry` 左侧 left / 右侧 right、`step_pct`、`max_lots`）；三、仓位（`position`）；四、应对（`respond`）；五、风控（`risk`）；另有回放设置（`replay`）。0.2 版的旧写法（这些参数都在 `grid` 一段）也照样认，`avr/config.py` 的 `normalize_rules` 读进来后会合成一份 `grid` 给回放代码用。

- **可选项默认不开**：`respond` 里的 `take_profit_half_percentile`（分批止盈）、`sell_on_fundamental_break`（基本面变坏卖出）、`max_hold_years`（时间止损），`position.correlation_group`（相关性分组），以及整段 `risk`（组合风控）。用户说要开时，用 `rules.yaml` 注释里写的常用值（分批止盈 30、时间止损 3 年、相关性分组 `{window_days: 120, threshold: 0.7, max_group_pct: 30}`、风控回撤 10% 降到 7 成、15% 降到 5 成、收窄到 5% 以内再等 20 个交易日），**写之前先把这组数告诉用户，问他要不要改**。
- **风控不进回放**：本项目不模拟整个组合，`risk` 只显示在「规则」页作为纪律提醒。用户问「风控回测结果」时如实说明。

## 用户要设计自己的策略

例：「帮我按我的想法设一套策略」「我想做自己的规则」「这些默认值不适合我」。

**先问清楚，再改文件。** 用户多半说不全自己要什么，直接改出来的规则常常不是他要的。按一套策略的五部分，一轮一轮地问：

- 每轮把当前能问的问题一次问完，编号，每题附上你的推荐答案（通常就是 `rules.yaml` 现在的值），措辞让用户回「是」就等于接受推荐。
- 等用户答完再问下一轮。前面的回答会决定后面问什么（比如选了右侧买入，才问用几日均线）。
- 能自己查到的事实（比如某个门槛现在能筛出多少只）自己跑 `run` 或 `backtest` 去查，不问用户。
- 用户说「不知道」的，用推荐值，并告诉他以后可以改。
- 所有分支都问完，把整套策略用大白话复述一遍，用户确认后再改 `rules.yaml` 和 `decisions.yaml`，然后 `check`、`run`，把漏斗每一步的数量告诉他。

要问的问题（按顺序，每部分挑相关的问）：

1. **选股（粗筛）**：用哪个股票池？估值和谁比：和自己的历史比（现在的做法），还是和同行比（现在不支持，要另写规则）？多低算低：历史分位多少？看 PB 还是 PE，还是任一个？哪些行业不看？现金流要多好？要不要「赚钱能力稳定」这一关，ROIC 门槛多少？
2. **选股（细筛）**：哪些判断没法用门槛写、要你自己拍板（壁垒在加强还是减弱、空间在变大还是变小）？你研究完一只，用「研究中」「确认可买」标出来，可以吗？确认可买以后，要不要让 AI 每天按你定的要点找新资料、看有没有变化（见下面「每天检查确认可买的要点」，会每天耗 AI 用量，推荐答案是先不开）？
3. **买入**：左侧（跌到位就买、越跌越买）还是右侧（跌到位后等企稳再买、越涨越买）？每隔多少加一格、最多几格？
4. **仓位**：观察、研究中、确认可买三档各占总资金多少？单只最多多少？最多同时拿几只？担不担心「看似分散、其实押同一个因子」，要不要开相关性分组？
5. **应对**：买入以后涨了，什么时候卖、要不要分批卖？跌了，止损线放在哪？基本面变坏是停止加格还是直接卖？买了几年还没回归要不要卖？**提醒用户：这些要在买之前想好，买入以后人就不客观了。**
6. **风控**：组合层面要不要设回撤降仓？回撤多少降到几成、多久恢复？（本项目不模拟组合，风控只写在「规则」页提醒自己照做。）

用户要的东西本项目做不到的（比如和同行比估值、趋势跟随策略、组合回测），如实说明，问他要不要先用最接近的设置，或者另写规则。

## 用户要标记自己的判断（细筛）

例：「把上汽集团改成研究中」「601088 确认可买」「把腾讯从研究中去掉」。

1. 改 `config/decisions.yaml`：两个列表「研究中」「确认可买」，写股票代码。没写的都算「观察池」。格式见 `avr/decisions.py` 开头。
2. **只有用户明确说了才改**。不要因为原因卡写得好、回放赚钱就自己把股票标成确认可买。
3. 跑 `python -m avr check`，再跑 `python -m avr run`（有缓存，很快），个股页「如果今天开始」的建议仓位会按新状态算。研究页和总览提醒栏每次打开现读这个文件，不用等 `run`。
4. 用户**第一次**把一只股票改成「确认可买」，而 `settings.yaml` 的 `ai_watch.enabled` 还是 `false` 时，顺带问一句要不要开每天检查（见下一节）。只问这一次，用户说不要就不再提。

## 每天检查确认可买的要点

例：「每天帮我看看确认可买的那几只有没有变化」「我接了万得，以后优先从万得找」。

做什么：每天按「确认可买」股票的跟踪假设（细筛定下的要点）找新资料，有就记进跟踪的证据，看板总览顶部的「要点有没有变化」栏会列出最近 14 天的新证据，反对的排前面。设置在 `config/settings.yaml` 的 `ai_watch` 段，默认关。

**三个时候问用户要不要开**：用户定完自己的策略时（细筛那组问题里）；用户加了新的资料来源时；用户第一次把股票改成「确认可买」时。每次都先说清：开了以后每天都会耗 AI 用量。**用户确认了才开**，不要自己开。

开的步骤：
1. 和用户确认三件事，每件给推荐答案：查哪些状态（推荐只查确认可买）；找资料的顺序（推荐只有 `search` 上网搜；用户接了别的资料来源，比如自己的研报库、付费数据、你所在 AI 工具里装的连接器，排在 `search` 前面，`search` 固定放最后兜底）；每天几点跑（推荐收盘后）。
2. 改 `settings.yaml`：`ai_watch.enabled: true`，按确认的结果改 `states`、`sources`。跑 `python -m avr check`。
3. 程序这一半：没设过 `daily --schedule` 的帮用户设上（它每天跑完股票池后会写 `tracking/_scan.md`）。只想要清单、不想每天跑股票池的，定时跑 `python -m avr track` 也行。
4. AI 这一半：在你所在的 AI 工具里设一个每天的定时任务（比如 Claude Code 的定时任务、Codex 的自动化，或者系统的 cron 调用你的命令行），时间排在第 3 步之后。任务内容就一句：「打开 tracking/_scan.md 照做，有反对证据或碰到『什么情况说明想错了』的，单独告诉我」。你所在的工具没有定时功能的，如实告诉用户，改成每天由用户对你说这一句。
5. 确认可买、但还没有跟踪的股票，清单里会列在「还没写要点」。下次和用户对话时先和他把要点定下来（按「跟踪」一节写成 2~4 条假设），定之前只查原因卡里写的原因有没有新消息。

照清单查的时候：按 `sources` 的顺序找，前面的来源找到了就不往后找；每条证据多写一项 `source`（从哪个来源找到的）；其余照「跟踪」一节，不替用户改假设的结论。

**接入了 Hub**：每天检查交给 Hub 的 `daily-watch` 工具（它按自己的股票池找资料，写进 Hub 的 `evidence/` 和 `hypothesis/`）。清单里会列出确认可买的股票，确认它们都在 Hub 的 `config/daily-watchlist-watchlist.md` 里，不在的告诉用户后按那个文件的格式加进去。本项目不再自己找资料。

关掉：`ai_watch.enabled` 改回 `false`，再删掉第 4 步的 AI 定时任务。

## 用户要回测（全股票池）

例：「跑一遍回测」「这套规则放到沪深300上表现怎样」。

1. 先告诉用户：要下载股票池里每只股票的行情。默认股票池 350 只，2026-12-07 实测约 3 分钟（当时已有 37 只的行情缓存），之后有缓存更快。
2. 跑 `python -m avr backtest`（试跑可以加 `--limit 20`，只跑几只用 `--symbols 600519 00700`）。
3. 把命令行打印的汇总告诉用户：多少只出现过买入信号、完整轮数和胜率、按规则平均收益和同期一直持有的对比。每只的结果在 `data/out/backtest.csv`。
4. 同时说清局限：一只一只股票的回放，不是组合回测；股票池是今天的成分股（幸存者偏差，结果偏好）；行业排除按今天的行业；第 4 步「赚钱能力稳定」和细筛状态不进回放。

## 用户要换股票池

例：「股票池换成中证500」「只看 600104、601088、00883」。

1. 改 `config/settings.yaml` 的 `universe`：指数写 `type: index` 和中证指数代码（文件里有常用代码），自己列股票写 `type: list` 和 `symbols`（A 股 6 位、港股 5 位）。多个股票池合在一起去重。
2. 跑 `python -m avr check`，再跑 `python -m avr run`。先告诉用户大概要多久：几只股票约 1 分钟；没有缓存的大指数第一次要下载年报，要十几分钟到半小时以上（`universe` 上方注释里有参考时间）。
3. 跑完的结果会替换掉看板上的快照结果。用户想回到自带快照，跑 `python -m avr snapshot --force`。
4. 只支持 A 股和港股代码。用户给美股或别的市场，告诉他现在不支持，不要硬塞进去。

## 用户要加一条新的筛选规则

例：「再加一步：股息率要大于 3%」。

1. 复制 `avr/rules/TEMPLATE.py` 为 `avr/rules/<名字>.py`，按文件里的说明写 `evaluate(ctx, symbol)`。
2. 需要参数就在 `config/rules.yaml` 顶层加一段同名参数，规则里用 `ctx.params("<名字>")` 读取。
3. 把 `<名字>` 加进 `config/rules.yaml` 的 `pipeline`，放在想要的位置。
4. 在 `tests/` 里加一个测试，至少覆盖「过」「没过」「数据缺失」三种情况。
5. 跑 `check`、`pytest`、`run --limit 20`。

规则拿数据只用 `ctx.fetch(...)`，不要在规则里直接调接口：这样数据会走缓存和数据源切换。

## 用户要加一个数据源

例：「我有 tushare 的 token」「我有一份自己整理的估值 Excel」。

- **Tushare**：已内置（`avr/sources/tushare_source.py`，A 股逐日估值和行情）。按文件开头的步骤启用：token 写进项目根目录 `.env`（一行 `TUSHARE_TOKEN=...`，已在 .gitignore；不要只写进 ~/.zshrc，`daily --schedule` 的自动任务读不到），`sources` 改成 `[csv, tushare, akshare]`，再 `probe 600036 --no-cache` 看估值后面是不是 `[tushare]`。

- **有现成文件（Excel/CSV）**：不用写代码。存成 CSV 放进 `data/custom/`，文件名和列名见 `avr/sources/csv_source.py` 开头。`csv` 已经排在 `settings.yaml` 的 `sources` 第一位，放进去就会优先用。
- **有接口**：复制 `avr/sources/TEMPLATE.py` 为 `avr/sources/<名字>_source.py`，只实现能提供的方法，返回格式按 `avr/sources/base.py` 开头的「数据约定」。把 `<名字>` 加进 `settings.yaml` 的 `sources`。密钥从环境变量读，不写进代码和配置文件。
- 写完用 `python -m avr probe 600519 --no-cache` 看每项数据是谁给的、对不对；再给格式转换函数写一个测试（参考 `tests/test_sources.py` 里 AKShare 的写法：用 `tests/fixtures/` 里的真实样本）。
- 加完以后问用户：这个来源里有公告、研报、新闻这类资料吗？有的话，要不要在每天检查确认可买的要点时优先从它找（排进 `ai_watch.sources`、放在 `search` 前面）？还没开每天检查的，顺带问要不要开（见「每天检查确认可买的要点」）。

## 用户要你查「为什么便宜」（原因卡）

1. 打开 `reasons/_queue.md`，那里是名单和做法。
2. 每只股票上网查最近一年的公告、财报、新闻。判断原因是暂时性（`temporary`）、结构性（`structural`）还是看不清（`unclear`）。
3. 按 `avr/reasons.py` 开头的格式写 `reasons/<代码>.md`，例如 `reasons/600519.SH.md`。
4. 硬性要求：
   - 每条依据都要有标题、真实可打开的链接、发布日期。找不到出处的说法不写。
   - 不编造数字、日期、链接。拿不准就写 `unclear`，并写清还缺什么信息。
   - 正文写三件事：市场在担心什么；为什么判断是暂时性或结构性；什么情况说明判断错了。
   - 看板默认只显示精简版，正文收起。所以字段区要写精简版：`summary` 一句话结论（60 字内）、`points` 市场担心的最多 4 个数字、`temporary` 和 `structural` 偏暂时、偏结构的理由、`wrong_if` 判断错的信号（各最多 3 条、每条 40 字内）。精简版里的每个数字都要在正文或出处里找得到。
5. 写完跑 `python -m avr check`，再跑 `python -m avr run` 让看板更新。

## 用户要开跟踪、写假设（跟踪）

**先看是不是接入了 Hub**：跑 `python -m avr check`，输出里有「接入 Hub：<路径>」就是接入了（判断方法见 `avr/hub.py` 开头）。接入了 Hub 时，**不要在 `tracking/` 新开跟踪**：假设按 Hub 的规则写进 Hub 工作区的 `hypothesis/`（模板和字段见 Hub 的 `system/integrations/hypothesis-tracker.md` 和 `system/integrations/object-model.md`），顶部 `linked_entities` 写股票代码，例如 `600104.SH`、`00700.HK`。`tracking/` 里已有的旧跟踪不动，用户要搬再按 Hub 模板重写。下面这一节只适用于没接入 Hub、单独使用的情况。

原因卡是你的初步扫描；跟踪是用户自己的持续研究。看板上每条假设是一张点开的小卡片：假设写 `short`（12 字内的短名），下一步要查的写进 `next`（最多 5 条，每条 50 字内），正文只写简短的想法，不要写长篇的现状总结（证据已经按假设列出来了）。一份跟踪是 `tracking/<名字>.md`，格式见 `avr/tracking.py` 开头，`tracking/example-*.md` 是示例。

- **开跟踪**：和用户一起定假设。每条假设写三件事：`text` 假设是什么、`verify` 怎么验证（看哪个数据、哪份报告）、`wrong_if` 什么情况说明想错了。先提 2~4 条给用户挑，用户点头再写进文件。假设要能被事实检验，不写「公司很好」这种验证不了的话。
- **找证据**：按每条假设的 `verify` 上网查。找到的记进 `evidence`：日期、对应假设、`direction`（support / against / neutral）、标题、真实可打开的链接、一句话说明，`by: ai`。没有出处的不写；不编造数字、日期、链接。
- **不替用户下结论**：不要自己改假设的 `status`。证据碰到 `wrong_if` 时，在回复里单独告诉用户，由用户决定改不改。
- **每天自动扫描**：用户想要时，把 `scan` 改成 `daily` 或 `weekly`，再帮用户设一个定时任务（Mac/Linux 用 cron 或你所在工具的定时功能，Windows 用「任务计划程序」）：先跑 `python -m avr track`，再让 AI 按 `tracking/_scan.md` 去查，查完把 `last_scanned` 改成当天。设之前告诉用户这会定期消耗 AI 用量。
- 写完跑 `python -m avr check`。看板的个股页（细筛区）和「研究」页每次打开现读文件，不用重跑 `run`。

## 目录

```
install.sh / install.ps1 一键安装；avr.sh / avr.bat / avr.command 装好后的快捷入口
docs/commands.md        命令参考；docs/gen_demo_gif.py 生成 README 动图（看板改版后重跑）
config/rules.yaml       所有门槛（用户最常改的文件），按选股、买入、仓位、应对、风控五部分排
config/decisions.yaml   细筛：用户标的「研究中」「确认可买」；avr/decisions.py 是格式和读取
config/settings.yaml    股票池、数据源顺序、缓存、端口
avr/pipeline.py         完整流程：股票池 → 逐步筛选 → 回放 → 写结果
avr/rules/              每个筛选步骤一个文件
avr/analytics.py        估值分位、现金流指标、ROIC 的计算
avr/strategy.py         网格回放（左侧/右侧、可选的应对）和「如果今天开始」的计划（含建议仓位）
avr/backtest.py         全股票池回测（backtest 命令）
avr/sources/            数据源（akshare / csv / demo / TEMPLATE）
avr/reasons.py          原因卡的格式和检查
avr/server.py, web/     看板网页（只读）
reasons/                真实数据的原因卡；demo/reasons/ 是演示用的虚构卡
tracking/               用户的跟踪（假设和证据）；avr/tracking.py 是格式和检查
data/                   缓存和结果（不进 git，删掉会重新生成）
snapshot/               项目自带的数据快照；发新版本前先 run 跑完整股票池，再 snapshot --make 重新打包
tests/                  测试；tests/fixtures/ 是真实接口返回的小样本
```

## 不要做的事

- 不要为了让测试通过去改测试的预期值，除非用户确认规则本来就变了。
- 不要把 `data/` 下的缓存或结果提交进 git。付费数据源（Tushare 等）下载的数据不能进快照，`snapshot --make` 会拒绝用到它们的结果，只打包 AKShare 缓存。
- 回放里的每一天只能用当天以前的数据（估值、年报都一样）。改回放代码时保持这一点，`tests/test_analytics.py` 和 `tests/test_strategy.py` 里有对应的检查。
