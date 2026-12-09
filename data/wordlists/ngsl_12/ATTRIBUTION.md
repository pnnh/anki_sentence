# NGSL 1.2 词表来源与许可

本目录下的三个 CSV 来自 New General Service List（NGSL）1.2，按上游原文件逐字节保存，未作任何修改。`checksums.json` 记录各文件的 SHA-256，`scripts/ngsl.py` 在加载前会校验；任何字节变动都会导致校验失败而不是静默使用。

## 文件

| 文件 | 上游文件名 | 用途 |
|---|---|---|
| `NGSL_12_stats.csv` | `NGSL_12_stats.csv` | 2,809 个词元的频次排名（SFI Rank 1–2809） |
| `NGSL_12_lemmatized.csv` | `NGSL_12_lemmatized_for_research.csv` | 词形 → 词元映射（10,126 个词形） |
| `NGSL_12_supplementary.csv` | `SUP_lemmatized.csv` | 52 个无排名的补充词（星期、月份、数词） |

上游页面：<https://www.newgeneralservicelist.com/new-general-service-list>
版本：NGSL 1.2，2023 年 4 月发布。
下载日期：2026-12-09。

## 许可

> New General Service List by Browne, C., Culligan, B., and Phillips, J. is licensed under a Creative Commons Attribution-ShareAlike 4.0 International License.

许可全文：<https://creativecommons.org/licenses/by-sa/4.0/>

本项目代码采用 AGPL-3.0，词表数据单独适用上述 CC BY-SA 4.0。基于本目录词表产生的衍生词表须同样以 CC BY-SA 4.0 提供并保留署名；对本项目卡片语料计算出的覆盖率等统计结果不改变卡片语料自身的许可。

## 引用

Browne, C., Culligan, B., & Phillips, J. (2013). The New General Service List. Retrieved from <https://www.newgeneralservicelist.com>.

## 使用说明

- 词形映射按字符串匹配，不区分词义。上游数据中有 5 个词形对应多个词元（`found`、`mine`、`left`、`rose`、`wound`），加载时取排名更高（更常用）的词元。
- 52 个补充词在 NGSL 中没有频次排名，只计入“全表覆盖”，不计入 top-1000 / top-2000。
