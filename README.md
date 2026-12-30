# dictionary — 词典原料表

从开源的 [ECDICT](https://github.com/skywind3000/ECDICT) 词库筛出主词库与词形还原表，再拼入一份开源短语动词清单，作为后续做词典/背词工具的三张原料表。

所有产物重新生成只需一条命令（只用 Python 标准库）：

```powershell
cd E:\Knowledge\dictionary
python build_vocab.py
```

## 目录结构

```
dictionary/
├── build_vocab.py                     构建脚本（约 160 行，纯标准库）
├── README.md                          本文件
├── .env                               本地密钥/模型配置（占位，已写进 .gitignore 与 .clineignore）
├── .gitignore                         忽略 .env 和 data/
├── .clineignore                       忽略 .env 和 data/
├── data/                              原始数据（只读输入，已忽略，不进版本库）
│   ├── raw/
│   │   └── ecdict.csv                 ECDICT 全量 770,611 条，66.0 MB
│   ├── ECDICT_README.md               ECDICT 官方字段说明（下载时一并保存）
│   └── sources/
│       ├── danilo_common-phrasals-verbs.csv   短语动词主清单（2,682 条 / 7,554 个义项）
│       ├── danilo_README.md
│       ├── wecan_phrasal.verbs.build.json     只取 derivatives 字段作短语动词变形
│       ├── wecan_README.md
│       └── ECDICT_LICENSE.txt                 MIT License
└── output/                            原料表（UTF-8 带 BOM，Excel 可双击直接打开）
    ├── core_words.csv                 主词库：frq 前 10,000 词
    ├── core_words_collins.csv         备选词库：collins ≥ 1 的 13,633 词
    ├── lemmas.csv                     词形还原表：57,016 个变形 → 原形
    └── phrasal_verbs.csv              短语动词表：2,676 条
```

## 数据来源

| 数据 | 地址 | 获取日期 | 备注 |
| --- | --- | --- | --- |
| ECDICT 主库 | `https://raw.githubusercontent.com/skywind3000/ECDICT/master/ecdict.csv`（仓库 skywind3000/ECDICT，master 分支当前版本） | 2026-12-29 | 66,009,548 字节；SHA256 `D1ECBDF9EE2B920AFB6F430CA6B6BB9F559588CF0DFF86E04BD255F9390843CC`；MIT 许可 |
| 短语动词清单 | `https://raw.githubusercontent.com/danilobatistaqueiroz/common-english-phrasal-verbs/main/common-phrasals-verbs.csv` | 2026-12-29 | 2,682 条短语动词、7,554 个义项（英文释义 + 葡萄牙语直译 + 英文例句）；SHA256 `51C0A03403DC7F5343C410B55C916F2F5BAE4C23617140B09F4581B28B530782`；仓库未声明 license |
| 短语动词变形 | `https://raw.githubusercontent.com/WithEnglishWeCan/generated-english-phrasal-verbs/master/phrasal.verbs.build.json` | 2026-12-29 | 3,350 条；只取 `derivatives`（如 abide by → abides by / abiding by / abided by），未采用其 frequency 与俄语翻译；仓库未声明 license |

> 许可提示：ECDICT 为 MIT。两份短语动词源仓库未附 license 文件，自己学习、离线使用没问题，若要公开分发这份短语动词表，请先向原作者确认或换用有明确许可的同量级清单（脚本只依赖列结构，替换 CSV 即可）。

## 输出表说明

### 1. `output/core_words.csv` — 主词库（10,000 行）

取 `frq > 0` 的词条按 **frq 升序**（并列时 bnc 靠前优先，再按词形字母序）取前 10,000 条。第 10,000 名是 `customize`（frq=11372），该名次无并列，切分干净；由于源库存在并列名次，表内 frq 最大到 11372（原始排名），`rank` 才是表内位次 1–10000。

| 列 | 说明 |
| --- | --- |
| rank | 本表位次 1–10000（即 frq 排序名次） |
| word | 单词（保留原大小写，共 141 个首字母大写词，如 China、English、DNA） |
| phonetic | 音标（270 个词源库即缺音标，留空） |
| translation | 中文释义（原样保留 ECDICT 文本；换行分隔符是**字面 `\n` 两个字符**，不是真换行） |
| definition | 英文释义（30 个词源库即缺，留空） |
| collins | 柯林斯星级 1–5（1,666 个词无星级，留空） |
| oxford | 是否牛津三千核心词（1 或空；3,176 个为 1） |
| tag | 考试标签，空格分隔：zk 中考 / gk 高考 / cet4 / cet6 / ky 考研 / toefl / ielts / gre（7,965 个词有标签） |
| bnc | BNC 词频排名（161 个词无排名，留空） |
| frq | 当代语料库词频排名（全部有值） |
| exchange | ECDICT 原始词形变化串（7,993 个词有；格式见下；已由 lemmas.csv 拆好，保留原字段便于对照） |

### 2. `output/core_words_collins.csv` — 备选/扩展词库（13,633 行）

`collins >= 1` 的全部词条，列结构同上；排序为 星级降序 → frq 升序（无 frq 排后）→ bnc 升序 → 字母序。星级分布：5★ 630、4★ 1,009、3★ 1,418、2★ 3,036、1★ 7,540。

与 `core_words.csv` 的关系：交集 8,334 词，仅 collins 有而 frq 前万没有的 5,299 词（多为 `according to`、`acid rain`、`age-old` 这类搭配/派生词），两者并集 15,299 词。想要"约 1.4 万词"的大词库就用这张表；想两者合并，按 `word.lower()` 并集即可。

### 3. `output/lemmas.csv` — 词形还原表（57,016 行）

从 `exchange` 拆出来，两个方向互相补全，一行一个变形（主键 = `form`）：

- 方向 ①：变形行自带 `0:原形/1:类型`（如 `perceived → 0:perceive/1:dp`），是权威映射，58,625 行；
- 方向 ②：原形行的 `p/d/i/3/s/r/t/f:变形` 列表（如 `be` 的 `p:was`），用来补全没有独立词条的变形（共补出 1,073 个，如 `was → be` 只在方向 ② 里有）。

| 列 | 说明 |
| --- | --- |
| form | 变形，小写 |
| lemma | 还原后的原形，小写（保证是 ECDICT 里存在的词条） |
| types | 该变形可能的语法角色，`\|` 分隔：past 过去式 / past_participle 过去分词 / present_participle 现在分词 / third_person_singular 第三人称单数 / plural 复数 / comparative 比较级 / superlative 最高级 / plural_variant 不规则复数变体（`f`，源 README 未记载，仅 4 处，如 fresco → frescos） |
| alt_lemmas | 同形异原的其它候选，`\|` 分隔；仅 231 个变形有（如 analyses → 主原形 analysis，alt 为 analyse；axes → ax / axe），主原形按词频高者优先 |
| lemma_frq | 主原形的 frq（无排名留空） |
| lemma_in_core | 主原形是否在 `core_words.csv` 的 10,000 词内（是=1，空=否；14,672 个是） |

类型分布（去重后按行计）：plural 28,184、present_participle 9,263、past+past_participle 8,021、third_person_singular+plural 4,522、third_person_singular 4,154、past 882、past_participle 792、comparative 692、superlative 498，其余为少量不规则组合。含空格的多词变形 18 个（如 showing off → show off）。

清洗规则（脚本内已写死）：

- 丢弃 `form == lemma` 的自环（源库里有 `abashed → 0:abashed` 这类噪声，共 2,229 条）；
- 丢弃原形不在 ECDICT 头词里的脏映射 1,137 条（源库把不存在的词当原形，如 `abacuses → abacuse`、`accustoming → accustome`，共 58,153 → 57,016）；
- 忽略 14 行带空值的畸形 exchange（如 `i:/p:`）。

已知局限：源库本身没给 `data → datum`、`people → person` 等少数不规则词的映射；同形异原只做到"主原形 + alt_lemmas"粒度的类型并集，未细分到"哪个原形对应哪个类型"。

### 4. `output/phrasal_verbs.csv` — 短语动词表（2,676 行）

| 列 | 说明 |
| --- | --- |
| phrasal_verb | 短语动词，统一小写、单个空格，按字母序（2 词 2,128 条、3 词 508、4 词 39、5 词 1） |
| translation_zh | 中文释义：ECDICT 有同名词条直接取；没有则去掉 something/somebody 等占位词再查（`look something up → look up`，共 134 条走此路）。2,079 条有中文（77.7%），597 条留空 |
| meanings_en | 英文释义：同一短语的多个义项去重后用 ` \| ` 连接（1,155 条多义，最多 29 义；全表 6,598 个义项，全部有值） |
| examples | 英文例句，` \| ` 连接，来自源清单；4,625 句覆盖 2,479 条短语 |
| forms | 短语动词变形（来自 wecan 的 derivatives），` \| ` 连接；5,076 个变形覆盖 1,639 条（如 give up → gives up / giving up / gave up / given up） |
| n_senses | 去重后的义项数 |
| ecdict_headword | 实际取中文释义用的 ECDICT 词条（与 phrasal_verb 不同时说明是归一化命中，如 `look something up` 对应 `look up`）；空 = ECDICT 无此词条 |

对源清单的清理：

- 2,682 条 → 2,676 条：源清单有 6 条漏了空格——`fitup / hangon / lookupon / runout / turnon` 按常见写法补空格后正好与已有词条重合（义项合并进去），`leaving`（其实是 leave 的 -ing 形式）不是短语动词，丢弃；
- 431 条短语存在完全重复的义项（共 721 行），按英文释义小写去重；
- wecan 的 derivatives 中有 159 条的变形串到了更短的短语上（`bail out of` 给的是 `bail out` 的变形、`boot up` 给的是 `boot` 的变形），按"变形尾部必须与短语其余部分一致"过滤，过滤后 `forms` 覆盖从 1,772 条降到 1,639 条，被滤空的（如 `run out of`）宁可留空也不写错。

已知局限：597 条无中文释义的短语动词多为较生僻条目（如 `account to`、`admire to`、`age out`），目前只有英文释义 + 例句，后续要补中文需另接翻译源；源清单的例句和释义以英式/澳式用法为主。

## 推荐用法（后续做词典/背词时的查词链）

1. 把输入 token 转小写；直接命中 `core_words.csv`（或 `core_words_collins.csv`）→ 取释义；
2. 未命中 → 查 `lemmas.csv` 的 `form` 得 `lemma`（多个候选看 `alt_lemmas`）→ 再查主词库；
3. 多词序列先按 `phrasal_verbs.csv` 的 `phrasal_verb` / `forms` 匹配短语（`forms` 已含 `gave up` 这类变形）；
4. 全部对齐均按小写匹配；ECDICT 本身大小写不敏感。

## 复现与校验

- 依赖：Python 3.8+ 标准库（csv / json / re / collections / pathlib），已在本机 Python 3.13.16 实测通过；
- 运行 `python build_vocab.py`，终端会打印四张表的行数摘要；
- 脚本输入为 `data/` 下三个原始文件，可重复运行、原地覆盖 `output/` 四张表，不联网。
