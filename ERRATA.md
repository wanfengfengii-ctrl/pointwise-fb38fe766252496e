# 单卡勘误发行

发行台沿用原发行、刊页、批注和复核结论接口。复核台另办勘误签准及撤准。两台分别以 `python3 -B -m app.intake.http` 启动，各自指定 `--db` 和 `--port`。新增可选 `--peer http://127.0.0.1:PORT` 指向对台。沿用原 JSON 和编号规则，`approval_id`、`adoption_id` 为调用方给定的标识。两台之间只经 HTTP，现有调用在未配置对台时仍可使用。

| 台与请求 | JSON 输入 | 成功结果 |
| --- | --- | --- |
| 复核台 `POST /errata-approvals` | `approval_id`、`item_id`、`page_id`、`base_edition_id`、`replacement_text` | 首次返回 201，正文含这五个字段及 `diagram_id`、`card_id`、`status: "approved"`。按签准号同参重投返回 200 和原签准正文。 |
| 复核台 `POST /errata-approvals/{approval_id}/revoke` | `{}` | 200，正文为 `approval_id` 和 `status: "revoked"`。已经撤成的原号仍返回相同结果。 |
| 复核台 `GET /errata-approvals/{approval_id}` | 无 | 可核实时返回 200 和签准字段，`status` 显示 `approved`、`revoked` 或 `adopted`。 |
| 发行台 `POST /errata-adoptions` | `adoption_id`、`diagram_id`、`approval_id`、`revision` | 首次成功返回 201，正文沿用 `POST /editions` 结果并附 `errata` 对象。成功号同参复领返回 200 和原正文。 |
| 发行台 `GET /errata-adoptions/{adoption_id}` | 无 | 成功号返回 200 和原采用正文。已知但待核的采用号返回 202。 |

复核项须已办结，`page_id` 须为该项的原纸页，卡号和图解取自该项在原页的具名出处。`base_edition_id` 指同图解拟接续的正式版，原纸页可以来自更早一版。`replacement_text` 使用原正式卡的非空全文规则。每个签准最多支持一次正式采用。拟采用的草稿采用前版的页序、页标识、页尺寸及卡片顺序和矩形。已有卡不得移动、换序、增删或兼改，换好这张卡的文字后正式页仍从原入口取用。

成功采用正文中的 `errata` 含 `adoption_id`、`approval_id`、`page_id`、`item_id` 和 `card_id`。`GET /editions/{diagram_id}` 在该正式版条目附相同的 `errata`，原版和普通发行条目保留原格式。当前正式版可与原纸页不同，`errata.page_id` 始终指实际被复核的纸页。查单只读，候核版不可从正式沿革或页入口领取。

发行台断联且签准尚未进入采用裁决时，复核台仍能撤准。撤准先成，后来的采用返回 409。采用先成，撤准返回 409。先后暂时不能核实时返回 202，正文含 `status: "pending"`，不带候核版或页号。已知的撤准或采用结果可按原号复领，重开后仍然有效。两台恢复连通后，原参重投可结清。相关图解的普通发行在采用待核时可以暂候，其他图解照常。普通版头若先变化，绑定旧前版的采用返回 409。版头过期、串件、未办复核、签准失效或排位不同返回 409。已确认未知的引用返回 404，无效入参返回 422。错误正文沿用 `error` 和 `message`。失败不产生正式新版。

## 工作日样例

运行 `python3 -B -m app.intake.desk_link` 可用两份独立临时库取得原页和复核项，并查看签准及采用的请求输入。起始版的 A、B 都写「走东门」，圈选只命中 A。签准后采用成功时，新页上的 A 写「走西门」，B 和旧页照旧。另起一组，在采用交接尚未送达时断开两台并撤准，迟到请求恢复送达后仍只有旧版。再起一组，让普通发行先把 B 改为「西门暂停开放」，签准绑定的旧前版已经过期，同一采用应拒办。已采用的示例可在成功回包丢失后重开并按原号复领。

`request_json` 可发送一次对台请求。`seed_errata` 使用原接口准备样例。`loopback_relay` 可插在任一方向或调用方前。`interrupt` 按可选方法及路径截住一条交换，`before` 等待转发前，`after` 等待收到完整上游响应后。等待命中后可放行或丢弃。`offline` 控制其余未被截住的流量。夹具独立核验原接口和中继，新增办理结果由交付后的服务核验。

运行清单沿用 `.pointwise-runtime.json` 版本 1 的 API 格式。`start` 以 argv 启动，监听由环境提供的 `127.0.0.1` 和端口，`readiness_path` 是可读入口。`setup` 是初始化命令列表，`verify` 和 `demo` 各是一条 argv。交付后 `verify` 执行原回归及勘误的 HTTP 业务断言，失败时退出非零。`demo` 运行真实请求并展示勘误结果。
