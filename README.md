# 社区易读图解工作坊

编排员用工作坊的具名讲解卡清单排出现场读页。助教可能拿着前一版的纸页，复核员需要知道实际被圈到的是哪张卡、纸上印了什么。接班员凭封存班册查到上一班的结论和仍需续办的原项目。

## 运行

要求 Python 3.11 和标准库。在项目根目录执行。数据库文件在退出后保留。重复启动或执行 `--init-only` 会补建缺失结构并保留已有数据。

```sh
python3 -B -m app.intake.http --db workshop.sqlite3 --port 8080
python3 -B check_project.py
python3 -B demo.py
```

服务默认监听 `127.0.0.1`。回归入口由项目控制台提供。demo 使用自动清理的独立临时库、固定班次和时钟，经本地 HTTP 执行合成工作日。

## 工作日

1. 编排员提交具名卡片的页尺寸和整数格排位，得到草稿修订号。
2. 编排员核对同坐标、同顺序的预览。可整体提交新排位，合法草稿修订可依原号读取。
3. 编排员以指定草稿及正式卡变更发行，领到发行号和各页的固定页号。
4. 助教按页号读取原页及印出的卡片。后续改版和服务重开都保留该页。
5. 助教带原页号和原圈选提交批注。全员符合资格时获得固定首执，每张原卡进入一条复核项。
6. 复核员读取队列并按项记下结论。不同批注的同卡项目分别处理。
7. 编排员用同一组接口改文、移页、增卡或撤下。以前签收的批注按原号复领，仍待首次办理的旧圈选按当前正式资格核定。
8. 接班员在已登记班次下封存并复领班册，对照原页出处、已办结论和未结项，凭原项目号续办。

## HTTP/JSON

下表中带花括号的路径段传实际值。需要传入的业务对象使用 JSON。`diagram_id`、`page_key`、`card_id`、`request_id`、`shift_id` 由调用方给定，可用字母、数字、下划线、点和连字符，长度为 1 至 96。系统生成的页号、发行号、复核项号和班册号为正整数。草稿修订号在图解内递增。

| 方法和路径 | 请求与结果 |
| --- | --- |
| `POST /drafts` | 输入 `diagram_id`、有序 `pages`，返回 201、`revision`、预览页和相对上次草稿的移动记录。每页含 `page_key`、`width`、`height` 和有序 `cards`。每个排位含 `card_id`、`rect`。同图解草稿内每张卡最多出现一次。允许空页，草稿至少含一页。 |
| `GET /drafts/{diagram_id}/{revision}` | 读取该草稿的 `pages` 预览。每张卡含从 1 开始的 `page_order`。 |
| `POST /editions` | 输入 `diagram_id`、`revision`、`changes`，返回 201、`edition_id`、`previous_edition_id` 和按草稿页序排列的 `pages` 引用。 |
| `GET /editions/{diagram_id}` | 按发行顺序读取 `editions`，每版含草稿修订号、前版及冻结页号。未发行的图解返回空数组。 |
| `GET /pages/{page_id}` | 取正式页的 `edition_id`、`diagram_id`、页标识、页序、尺寸和有序 `cards`。每张卡含 `card_id`、`text`、`rect`、`page_order`。 |
| `POST /comments` | 输入 `request_id`、`diagram_id`、`page_id`、`rect`。首次成功返回 201 和 `receipt`，已成立同参复领返回 200 和相同的 `receipt`。 |
| `GET /receipts/{request_id}` | 读取首执。含原请求号、图解、页号、圈选、UTC 签收时间、核定所据发行号及 `members`。每个成员含 `card_id`、`page_order` 及原印 `text`。 |
| `GET /reviews` | 读取 `items`，每项含原请求、原页、卡号、页序、签收时间、项目号、状态和结论。接受可选查询参数 `diagram_id`、`request_id`。 |
| `GET /reviews/outstanding` | 按与队列相同的顺序及可选参数读取当前待办。 |
| `POST /reviews/{item_id}/resolve` | 输入非空字符串 `conclusion`，返回该项。相同结论可重送。 |
| `POST /shifts` | 登记 `shift_id`、非空 `diagram_ids` 和 UTC 整数秒 `start`、`end`。同号同范围可重送，图解顺序无关。 |
| `POST /handovers` | 输入 `shift_id`，返回 201 和一个新冻结班册。含 `handover_id`、班次范围、具印出出处的 `entries`、`resolved_item_ids`、`outstanding_item_ids`。可为同一班次封存不同时间的视图。 |
| `GET /handovers/{handover_id}` | 按原号读取封存时的班册。 |

`changes` 的每条操作含 `op` 和 `card_id`。`add`、`edit` 各带非空字符串 `text`，`withdraw` 撤下卡片。`move` 可显式确认草稿推导出的实际移位，须带目标 `page_key` 和 `rect`。草稿中已生效卡的移动可从新排位直接推导。可在一版同时改文和移位。新增和撤下分别独占该卡在该版的变更。发行草稿须恰好包含变更后全部有效卡，撤下须明确声明。已撤下的卡号在本图解中不能重新启用。不同卡号即使文字相同也独立。

矩形可写为 `[x, y, width, height]`，也可用带 `left`、`top`、`right`、`bottom` 的对象。坐标以页左上为原点，两轴向右及向下，均为整数格。宽高必须为正，排位整体在页界内。圈选可延伸到页外，只有与原印卡片的正面积交叠计入选中。边界或角接触面积为零。队列按成功签收登记顺序及原页序排列。班次按签收时间筛选，含 `start`，不含 `end`。

错误响应含 `error` 和 `message`。无效输入、越界布局、无效发行变更和无选中返回 422。未知页、草稿、成功首执、复核项、班次或班册返回 404。原页归属错误返回 422。撤下导致的整笔重圈、请求改参、结论冲突、班次冲突或班册来源无法核对返回 409。合法原页的空选或重圈会保留原请求参数，仍无成功首执或新增队列项。两种等价矩形写法比较为同参，命中相同卡片的不同矩形仍为改参。发行和签收按已提交状态裁决，成功响应在事务提交后发送。
