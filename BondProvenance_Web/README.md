# BondProvenance Web · 代谢酶候选预测工作台

基于 `BondProvenance_Web_Bundle_20261222` 推理包搭建的网站：在浏览器中 **在线绘制化学结构式**，自动得到 SMILES，调用冻结的 V15 四视角几何融合基线，输出 **下游（底物 → 候选酶）** 或 **上游（产物 → 候选酶）** 的基因排序；每条结果卡片与反应示意图都会带上查询分子的 2D 结构式图。

> 目录位置：`D:\zuxue\BondProvenance_Web`  
> 默认推理包位置：`..\BondProvenance_Web_Bundle_20261222`（可用环境变量 `BP_BUNDLE_DIR` 覆盖）

---

## 1. 一键启动

当前机器已装好依赖（`D:\zuxue\.venv313`）。双击或在 PowerShell 中运行：

```powershell
cd D:\zuxue\BondProvenance_Web
.\start.ps1
```

然后打开浏览器访问 <http://127.0.0.1:8000>。

等价的手动命令：

```powershell
cd D:\zuxue\BondProvenance_Web
D:\zuxue\.venv313\Scripts\python.exe -m uvicorn app:app --host 127.0.0.1 --port 8000 --workers 1
```

- 必须使用 `--workers 1`：模型常驻进程内存，多 worker 会重复占用内存。
- 首次启动会加载 4 个 seed 的 ChemBERTa / CNN / ESM-residual MLP（CPU 约 5–10 秒）。
- 默认自动选择设备（检测到 CUDA 时用 GPU，否则 CPU）；可设 `$env:BP_DEVICE="cpu"` 强制 CPU，或用 `.\start.ps1 -Device cpu`。
- 局域网 / 公网访问可把 host 改为 `0.0.0.0`：`.\start.ps1 -BindHost 0.0.0.0 -Port 8000`。

### 新环境安装

```bash
# 1) 先装 PyTorch（CPU 示例；GPU 按 CUDA 版本选择 index-url）
pip install torch --index-url https://download.pytorch.org/whl/cpu
# 2) 再装网站与推理依赖
pip install -r requirements.txt
```

---

## 2. 网站功能

| 功能 | 说明 |
| --- | --- |
| 在线画结构式 | 内嵌 JSME 分子编辑器（本地静态资源，不依赖外部 CDN）；支持键、元素、电荷、立体化学、清空、示例分子 |
| SMILES 同步 | 画板修改后自动同步 SMILES 并实时预览；也可粘贴 SMILES 后点“应用 SMILES”回填画板 |
| 实时结构预览 | 后端用 RDKit 生成透明底 SVG，并计算分子式、分子量、LogP、TPSA、HBD、HBA、可旋转键、芳香环 |
| 双向预测 | 下游（底物）/ 上游（产物）方向切换 + Top-K（5/10/20/30/50） |
| 带结构式的结果 | Top-1 大卡片 + 其余候选卡片，每张卡片都带查询分子的结构式缩略图与角色标签 |
| 反应角色示意 | 下游：查询底物结构 → 候选酶（Top1）→ 另一侧“未预测”；上游：另一侧“未预测” → 候选酶逆推 → 查询产物结构 |
| 结果导出 | JSON、CSV（带 BOM，Excel 可直接打开）、结构图 SVG、结构图 PNG（2× 白底） |
| 查询分子的已知配对 | 若查询分子在知识库中有记录：上游预测列出“已知上游反应物 → 查询产物”，下游预测列出“查询底物 → 已知下游产物”，并给出对应酶与模型排名 |
| 酶 → 已知反应配对 | 每张候选酶卡片都有“已知反应配对”按钮；点开查看该酶已收录的全部底物 → 产物结构、辅因子、RHEA/PMID 来源，支持加载更多 |
| 说明与免责声明 | 模型卡片、默认权重、OOF Hit@5 ≈ 82.4%、使用限制均展示在页面上 |

### 关于“知道酶就能知道对应产物和上游反应物”

推理包本身（`web_inference.Predictor`）只输出 **基因排名 + log-score**，不生成分子结构。为了回答“知道酶后对应的产物/上游反应物是什么”，网站额外增加了**已知反应配对知识库**：

- 数据源：`Rhea/UniProt`（reviewed human，ECO:0000269 证据 + global strict equations）与 `P450Rdb v2`（Homo sapiens 配对）。
- 规模：当前整理出 **5,039 条 酶–反应 配对，覆盖 870 个人源基因**（见 `data/reaction_kb.json`，由 `tools/build_reaction_kb.py` 生成）。
- 两种用法：
  1. **按查询分子**：用 InChIKey 连接性层匹配；若知识库收录了该分子的反应，结果区“已知反应配对”卡片直接显示配对分子结构、相关酶（模型 Top-K 命中的基因会标注 `模型 #rank`）、RHEA 编号和 PMID；若未收录则显示空状态并引导查看候选酶记录。
  2. **按候选酶**：点击任意结果卡片的“已知反应配对 N”，弹窗按“底物 → 产物”展示该酶已收录的反应（含查询分子的优先），辅因子用标签列出，支持“加载更多”。
- 重要边界：这是**数据库已知反应查询**，不是模型生成的新反应；知识库只覆盖有记录的酶/分子（例如 BCHE、PON1、NAT2 等尚未被当前知识库覆盖），**未收录 ≠ 没有该功能**；页面与弹窗均保留该提示。

### 关于“另一侧分子结构”的重要说明

- 结果卡片与“反应角色示意”中带结构式的方框始终是 **你绘制/输入的查询分子**（下游 = 底物，上游 = 产物）。
- 模型本身不生成另一侧结构；“反应角色示意”里的另一侧仍用占位框标为“未预测”。
- 真实的另一侧分子结构只会出现在“已知反应配对”与酶弹窗中，来源是上述知识库；没有记录时不会伪造。
- 如果以后接入反应产物预测模型或反应规则库，可在 `/api/analyze` 返回结构中增加预测配对分子，并在 `static/js/app.js` 的 `renderKnownPairs()` / `renderScheme()` 中渲染。

---

## 3. 目录结构

```
BondProvenance_Web/
├─ app.py                  # FastAPI 后端：/、/health、/api/render、/api/analyze、/api/enzyme_reactions、/predict
├─ reaction_kb.py          # 已知反应知识库索引与查询
├─ requirements.txt
├─ start.ps1 / start.bat   # 一键启动脚本
├─ README.md
├─ data/reaction_kb.json   # 5,039 条 酶–反应 配对（≈3.6 MB）
├─ tools/build_reaction_kb.py  # 从本地 Rhea/UniProt 证据与 P450Rdb 重建知识库
├─ tests/test_api.py       # 接口自测（标准库 urllib，无需 pytest）
└─ static/
   ├─ index.html           # 页面结构
   ├─ favicon.svg
   ├─ css/style.css        # 站点样式（响应式）
   ├─ js/app.js            # 编辑器同步、预览、预测、结果渲染、知识库弹窗、导出
   └─ vendor/jsme/         # JSME 2024-04-29 本地副本（BSD-3-Clause）
```

重建知识库（仅当上游证据文件更新时；依赖工作区里的 Lean 数据与 V5 归档）：

```powershell
cd D:\zuxue\BondProvenance_Web
D:\zuxue\.venv313\Scripts\python.exe tools\build_reaction_kb.py
```

推理包保持原样未修改，SHA256SUMS 仍可通过 `scripts/verify_bundle.py` 校验。

---

## 4. API 说明

启动后交互式文档：<http://127.0.0.1:8000/docs>

### `GET /health`

```json
{
  "status": "ok",
  "device": "cpu",
  "n_genes": 1751,
  "model_loaded": true,
  "bundle": "D:\\zuxue\\BondProvenance_Web_Bundle_20261222",
  "weights": {"chem": 0.4, "cnn": 0.2, "mlp_atompair": 0.0, "mlp_esm": 0.4},
  "kb": {"available": true, "n_reactions": 5039, "n_genes": 870, "version": "2026-12-22", "sources": ["..."]}
}
```

### `POST /api/render`

请求：`{"smiles": "CC(=O)Oc1ccccc1C(=O)O", "width": 720, "height": 420}`  
返回：规范化 SMILES、分子描述符（`molecule`）、透明底结构图 `structure_svg`。非法 SMILES 返回 `400` 与中文错误说明。

### `POST /api/analyze`

请求：`{"smiles": "CC(=O)Oc1ccccc1C(=O)O", "role": "downstream", "top_k": 10}`

返回字段（节选）：

```json
{
  "smiles": "CC(=O)Oc1ccccc1C(=O)O",
  "role": "downstream",
  "top_k": [{"rank": 1, "gene": "CES2", "score": -2.31, "bar_pct": 100.0, "known_reaction_count": 5, "known_query_reaction_count": 0}],
  "known_pairs": {"available": true, "query_role": "downstream", "partner_role": "product", "total_groups": 0, "shown": 0, "items": []},
  "kb": {"available": true, "n_reactions": 5039, "n_genes": 870, "version": "2026-12-22", "sources": ["..."]},
  "molecule": {"formula": "C9H8O4", "molecular_weight": 180.16, "logp": 1.31, "tpsa": 63.6},
  "structure_svg": "<svg ...>...</svg>",
  "thumb_svg": "<svg ...>...</svg>",
  "inference_ms": 780.0,
  "elapsed_ms": 820.0,
  "cached": false,
  "model": {"n_genes": 1751, "device": "cpu", "weights": {"chem": 0.4, "cnn": 0.2, "mlp_atompair": 0.0, "mlp_esm": 0.4}},
  "note": "Scores are unnormalized geometric-fusion log-scores; ..."
}
```

- 预测结果按 `(canonical SMILES, role, top_k)` 做内存 LRU 缓存（最多 256 条）。
- 推理过程加线程锁，避免并发请求同时进入模型。
- `score` 为未归一化的几何融合 log-score，越高越靠前；不是校准概率，也不是实验/临床结论。
- `bar_pct` 仅为本次返回 Top-K 内的可视化相对缩放（12–100），不是概率。
- `known_pairs` 是查询分子在知识库中的已知配对：`partner_role = product` 表示下游预测时列出已知下游产物；`partner_role = substrate` 表示上游预测时列出已知上游反应物。每个 item 含 `partners`（含 `svg` 结构式）、`cofactors`、`genes`、`candidate_genes`（模型 Top-K 命中及排名）、`reaction_ids`、`sources`、`pmids`。

### `GET /api/enzyme_reactions`

查看某个酶在知识库里收录的已知反应配对（弹窗使用）：

```
GET /api/enzyme_reactions?gene=CYP3A4&query_smiles=CC12CCC3C(C1CCC2O)CCC4=CC(=O)CCC34C&role=downstream&limit=8&offset=0
```

- `gene` 必填；`query_smiles`、`role` 可选（用于优先展示含查询分子的反应并高亮）。
- 返回 `total`、`matches_query_total`、`has_more`、`items`；每个 item 的 `substrates` / `products` 为分子数组，非辅因子分子带 `svg`，查询分子带 `is_query: true`（其 `svg` 为 `null`，前端复用查询结构图），辅因子仅返回标签/分子式用于文本 chip。
- 按“含查询分子 → 方向匹配 → 主配对”排序；`offset` + `limit` 支持“加载更多”（单页最多 30 条）。

### `POST /predict`（与原推理包兼容）

请求/响应 schema 与压缩包里的 `src/web_server.py` 一致：

```bash
curl -X POST http://127.0.0.1:8000/predict \
  -H "Content-Type: application/json" \
  -d '{"smiles":"CC(=O)Oc1ccccc1C(=O)O","role":"downstream","top_k":10}'
```

---

## 5. 环境变量

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `BP_BUNDLE_DIR` | `..\BondProvenance_Web_Bundle_20261222` | 推理包目录 |
| `BP_REACTION_KB` | `data\reaction_kb.json` | 已知反应知识库文件 |
| `BP_DEVICE` | 自动（有 CUDA 用 cuda，否则 cpu） | 推理设备 |
| `BP_HOST` | `127.0.0.1` | `python app.py` / 启动脚本监听地址 |
| `BP_PORT` | `8000` | 端口 |
| `BP_PYTHON` | `D:\zuxue\.venv313\Scripts\python.exe`（存在时） | `start.ps1` / `start.bat` 使用的 Python |

---

## 6. 自测

```powershell
# 后端接口测试（需服务已启动在 8000 端口；当前 12 项应全部 PASS）
D:\zuxue\.venv313\Scripts\python.exe tests\test_api.py

# 原推理包完整性自检
cd ..\BondProvenance_Web_Bundle_20261222
$env:HF_HUB_OFFLINE="1"; $env:TRANSFORMERS_OFFLINE="1"
D:\zuxue\.venv313\Scripts\python.exe scripts\verify_bundle.py
```

## 7. 部署提醒

- 公网部署建议放在 Nginx / Caddy 反向代理之后，启用 HTTPS，并给 `/api/*` 加限流。
- 单进程内存约 1.5–2.5 GB（含权重与运行时）；演示/小流量 2–4 vCPU、8 GB 内存即可。
- 网站是演示性质，不提供用户系统与数据持久化；如需历史记录可后续接入 SQLite / Redis。
- 请保留页面上的“使用限制”与分数解读说明，不要将 `score` 宣传为概率或实验结论。

## 8. 第三方组件

- **JSME**（分子编辑器，BSD-3-Clause，© Peter Ertl & Bruno Bienfait）：`static/vendor/jsme/`，许可文本见 `license.txt`；建议引用 Bienfait & Ertl, *J. Cheminform.* 2013, 5:24。
- **RDKit**（结构渲染与描述符）、**FastAPI / Uvicorn**、**PyTorch / Transformers**（推理包依赖）。
- **Rhea / UniProt** 与 **P450Rdb v2**：仅作为已知反应配对知识库的数据来源，派生数据见 `data/reaction_kb.json`；正式发表或公开部署前请按各自数据库许可与引用要求署名。
