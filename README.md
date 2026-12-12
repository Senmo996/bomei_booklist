# 爱推理的博美熊 · 阅读红黑榜

[阅读书单](reports/booklist.md) · [下载离线网页](https://github.com/Senmo996/bomei_booklist/raw/refs/heads/main/reports/booklist.html) · [更新记录和手动运行](https://github.com/Senmo996/bomei_booklist/actions/workflows/weekly.yml)

## 每周自动更新

GitHub Actions 每周一北京时间 09:17 检查新投稿。运行时间可能受排队影响。也可在 Actions 的“每周更新博美熊书单”里选择 Run workflow，留空自动发现，或填入要补录的 BV 号。系统只接受目标 UP 主的投稿。

没有新投稿时不下载模型、不改动书单。发现新 BV 号后，运行机优先读取公开中文字幕，必要时用 FFmpeg、SenseVoice 提取音频转写，再用本地 Ollama 和 Qwen3 4B 提取书评。仅为新书尝试匹配豆瓣。旧书保留首次出处，后续评价和熊熊评分可补入。全程无需个人登录凭证或付费模型接口。

归档保存在 `data/library/`，包含校验过的书评条目、简短引文和时间点。完整转写、音频、模型、Cookie 和日志均不提交。下载仓库后可直接运行 `python booklist.py report` 离线重建。手工分析新投稿后执行 `python weekly.py export` 可生成对应归档，单次导入的 BV 号也要保存在 `data/author-207610257.txt`。

投稿列表访问受限时任务会报错，原书单保留。部分视频失败时只提交已完成的投稿，其余等待重试。纯画面书单、书名转写偏差或未说出口的分数仍可能需要人工核对。公开仓库连续 60 天无活动时，[GitHub 可能停用定时运行](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule)，可在 Actions 重新启用。

[UP 主空间](https://space.bilibili.com/207610257/video) · UID 207610257。所有流程均可在命令行运行。B 站只读取公开资料。豆瓣默认匿名访问，可按下方说明为豆瓣读书单独配置登录文件。

## 看结果

- [离线书单](reports/booklist.html)：切换红榜、黑榜和待判；按书名、作者、关键词检索，筛选题材和豆瓣评分。页面已内嵌数据，只有点外链时才会打开网站。
- [Markdown 书单](reports/booklist.md)：按类别阅读。书名链接至豆瓣，时间链接至 B 站视频。
- [JSON 明细](reports/booklist.json)：每本书只占一条，包含 `first` 首次出处、`evidence` 评价出处、`quote` 转写节选、`rating` UP 主总评和 `douban` 分数/人数/版本/查询日期。待处理视频和未通过校验的数量单列。

## 熊熊评分

在离线书单的“全部评分”菜单选“有熊熊评分”，或选择“熊熊评分从高到低”跨题材排序。点击熊熊评分或“打分”时间链接可回到原视频。两个分数独立显示，豆瓣评分保留原有来源。

只收录明确标为“熊熊评分”或“熊熊打分”的 10 分制总分。个人星级、估分区间、单项分、排名和豆瓣评分都不换算。合评的两册共享一次打分，并在书目中注明。每本书取符合筛选规则的第一次明确熊熊评分，允许在首次评价后补录，保持原来的首次出处、评价和榜单归属。

JSON 的 `xiong_rating` 为 `null` 或包含 `score`、`source`、`method` 的对象。合评另有 `scope`，口播另有 `quote`。原 `rating` 仍保留评价原文中的星级、榜单位置或其他评级。新提取会用 `xiong_id` 和 `xiong_quote` 记录打分的转写段及原句。仅在画面中显示的分数需要人工核对后填入 `xiong_ratings.json`。按 BV 号、校正后的书名填写 `score` 和秒数 `start`，可选分 P 编号 `page` 和合评说明 `scope`。修改后执行离线重建即可。

## 统计口径

开箱、藏书盘点（含书房参观和收纳）、年度阅读回顾、书店探店均不作为收录或评价出处。年度阅读回顾指汇总展示当年读过的书。月度复盘、逐本点评的年度红黑榜和专题推荐仍参与统计。

按发布日期、发布时间和分 P 时间排序，统一书名的大小写、空格和部分标点，按人工对照表合并译名、简称和同音错字。同名异书按作者区分，独立续作和不同分册分列。

- 一本书最早出现在排除的视频中，要等其他视频专门点评它的内容或阅读体验才收录。后续只列书名、谈装帧和库存、类比或顺带提到，都不算。褒贬参半的专门点评也可收录，没明确倾向时留在待判。
- 一本书最早在正常来源出现，按原规则保留第一条记录。之后的开箱或盘点不会覆盖它，也不会让它从待判进入红黑榜。
- 每本书只列一次。`first` 指首次符合规则的出处，`evidence` 优先取第一次明确评价。后来改变看法不改写第一次结论。
- 筛选发生在汇总阶段。保留原始转写和提取缓存，以区分最初的展示和后续评价。新投稿仍会走提取流程。JSON 中 `source_filter` 记录各类排除数量、保留投稿数、移除书目数和因后续专评收录的书目数。

红榜包含明确高评、推荐和选入推荐书单的作品；黑榜区分明确劝退与个人不喜欢。仅提到、待读、观点不明或书名存疑的进入待判，不用豆瓣分代替 UP 主观点。正文中的小类来自书目题材或 UP 主分类，不是按视频排列。

自动识别主要依据标题、简介、公开字幕或口播。部分以画面为主的投稿补录了书名和时间，未逐一识别背景书架。时间指向相应片段起点，可能早于具体语句。同名异书、不同版本及同音词仍可能漏合并或误合并。

豆瓣分数优先采用对应版本的详情页记录。标有“索引快照”的来自豆瓣公开网页索引，可能早于查阅日期。标有“视频快照”的来自视频画面中的豆瓣评分，标注日期是视频发布日期，点击分数可回看。个人星级、友邻评分和单卷分数不作为整部作品的豆瓣评分。没有可靠分数时留空。离线书单可按“缺少作者”“未取得评分”“视频快照”筛选。

## 命令

在当前项目目录用 PowerShell 执行：

```powershell
Set-Location -LiteralPath '.\bomei_booklist'
$py = '.\.venv\Scripts\python.exe'
& $py booklist.py report
```

重建报告默认离线，使用已保存的转写和书评。清单中还有未处理视频时，报告仍会生成，退出码为 1。所有命令共用本项目的缓存，不同 UP 主应分目录处理。

**单条或日常增量更新：**

```powershell
& $py booklist.py video BV1xiygzeEpw
& $py booklist.py author 207610257 --limit 3 --extract codex
& $py booklist.py author 207610257 --extract codex
```

首次运行建议先小批量验证。上面的最后一行会刷新全部公开投稿清单，复用已完成的结果，不只处理最新三条。可用含 BV 号的完整链接代替单个 BV 号。新视频先试公开中文字幕，失败或不存在时只取音轨，FFmpeg 转单声道后经 Silero VAD 和 SenseVoice 在本机 CPU 转写。`--audio-only` 可跳过字幕；`--keep-audio` 保留成功转写的音轨；`--threads 4` 设置识别线程。默认自动查询新书的豆瓣数据；`--no-douban` 可禁止豆瓣联网。

**全量分阶段运行**（适合大量投稿和断点恢复）：

```powershell
& $py booklist.py author 207610257 --list-only
& $py collect.py
& $py analyze.py
& $py ratings.py
& $py booklist.py report
```

1. 第一行分页获取 BV 清单。若暂时受限，保留 `data/author-207610257.partial.txt`；稍后重试。也可以用 `& $py booklist.py batch .\ids.txt --extract codex` 处理自备的 UTF-8 BV 清单，顺序去重。
2. `collect.py` 从清单最早一端开始，保存 `data/<BV>/transcript.json` 和带时间的 `transcript.txt`。多 P 合并，已有结果会跳过。列表和转写请求遇到访问限制时停止，不会绕过验证。
3. `analyze.py` 按视频调用已登录的 Codex CLI，最多 3 路并发，会消耗账户额度。仅将标题、简介、转写和书名对照表送给模型；语音识别在本地。结构化结果先校验原始书名和引文是否出现在指定片段里，再写入 `extracted.json`。极少文字的画面型投稿需要另行核对。请留意终端中的失败提示。
4. `ratings.py` 先补红黑榜，再补待判中书名已确认的条目，分批写入 `data/douban.json`。查不到唯一版本时不填分数，保留豆瓣搜索入口。手工指定版本优先；同作者的多版本候选可采用豆瓣返回的首个匹配版本。
5. 若要流水线处理，在不同终端分别执行 `collect.py`、`analyze.py --watch`、`ratings.py --watch`。后两者空闲 8、15 分钟后退出。每个阶段只开一个实例，结束后再重建最终报告。不要同时运行另一个联网汇总任务。

**不调用 Codex 的替代方案：**

- 不传 `--extract` 时，`booklist.py video / batch / author` 默认只为待处理视频生成 `prompt.txt`，可按提示手动填写 `reviews/<BV>.json`。
- `& $py booklist.py video BV1xiygzeEpw --extract ollama --model qwen3:8b` 使用已启动的本机 Ollama，需替换为本机支持 JSON Schema 的模型名；不会自动下载模型。请勿用云端标签处理希望留在本机的文本。

## 补查豆瓣

```powershell
& $py booklist.py report --retry-douban
```

此命令只重查书名已确认且缺作者或评分的书，包括之前未匹配到的条目。手工录入的作者优先。写入缓存后可反复离线生成书单。遇到验证或网络异常时暂停本轮请求并保留已获取的结果。

浏览器的登录状态不会自动传给 CLI。如果已有只含豆瓣登录信息的 Netscape 格式 Cookie 文件，可在本机临时指定路径。请把文件放在项目和共享目录之外，用实际路径替换下面的示例。无需发送 Cookie 内容。

```powershell
$env:DOUBAN_COOKIE_FILE = 'D:\Private\douban-cookies.txt'
try {
    & $py booklist.py report --retry-douban
} finally {
    Remove-Item Env:DOUBAN_COOKIE_FILE -ErrorAction SilentlyContinue
}
```

离线重建不会读取该文件。联网时仅将有效的豆瓣站点 Cookie 用于 HTTPS 豆瓣读书请求，不跟随跨站重定向。Cookie 不写入书单或数据缓存。登录后仍可能遇到安全验证。

## 校对与维护

- `source_rules.json` 的 `sources` 按 BV 号覆盖标题及开场口播的自动分类，可填“开箱”“藏书盘点”“年度阅读回顾”“书店探店”或“保留”。旧缓存缺少 `reviewed` 时，默认将有明确态度的条目视为专评。`reviews` 按 BV 号和校正后的书名覆盖判定，`true` 代表有专门评价，`false` 代表顺带提及，`*` 适用于该视频其余书。该判定只影响最早在排除来源出现的书，不决定红黑榜。
- 新提取结果用 `reviewed` 标记是否专门评价。手工核对时可直接在 `reviews/<BV>.json` 的条目中填写这个布尔字段。修改规则后执行 `& $py booklist.py report` 即可离线重建。

- `aliases.json`：原始转写中的书名 → 已核对书名。请勿直接改动转写来通过校验。
- `corrections.json`：全局（键为 `*`）或按 BV 号纠正提取后的书名。同书异名映射到同一标准名；非书名可映射到空字符串。按 BV 的规则优先。
- `reviews/<BV>.json`：核对过的评价，优先于相同书名的自动结果。参考 [单条样例](reviews/BV1xiygzeEpw.json)。`title_id` 和 `evidence_id` 对应转写编号；0 指标题或简介。`quote` 为原文连续片段，最长 48 字。可选字段包括 `title`、`author`、`category`。
- `visual/<BV>.json`：画面核对的书名和时间，`frames` 每行是帧号、书名，秒数等于帧号除以 `fps`。只有明确表态或推荐书单才填 `notes`。
- `rejected.json`：源文核验未通过的候选，原始结果在同目录的 `draft.json`。在项目根目录 `repairs.json` 以 BV 号和书名指定需修复的字段，复核为误识别时填空对象。
- `metadata.json` 记录已核对的作者和分类。`homonyms` 内的同名作品用作者区分，例如《宿命》的两位不同作者。补录同一期的同名异书时，给 `title` 加上全角括号与作者名。若已知同名但作者未明，则书目保留在待判中。`alternate_titles` 中的再版书名可以在离线书单中检索。`unverified` 中的书名需要另行确认。
- `douban_ids.json` 可指定“标准书名 → 豆瓣条目数字 ID”，优先于 `data/editions.json` 的备选版本。运行 `& $py booklist.py report --fill-douban` 查询新增或修改过 ID 的书。需要更新所有快照时才用 `--refresh-douban`。网络异常保留已有数据。
- `data/index_scores.json` 保存公开索引和视频快照。`checked_on` 是核对日期，`source_url` 指向索引页或视频时间点，`video_date` 为视频发布日期。快照与指定版本 ID 不符时不展示。`metadata.json` 的 `search_aliases` 收录旧转写，方便搜索纠正过的书名。
- 除自动缓存外，更新人工对照表后重新执行 `& $py booklist.py report` 即可应用，无需重跑语音识别。可用 `& $py -m unittest -v` 执行离线测试。

## 新电脑安装

已生成的三份报告可直接阅读。重新运行脚本建议 Python 3.11，并确保 FFmpeg 在 PATH 中。仓库不含虚拟环境、音视频或语音模型。首次转写无字幕视频要下载约 240 MB 模型并校验 SHA-256。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe booklist.py report
```

Codex 模式还需要支持 `codex exec` 及结构化输出的 Codex CLI 和有效登录。所有临时模型与数据在项目内的 `.cache` 和 `data` 目录中。
