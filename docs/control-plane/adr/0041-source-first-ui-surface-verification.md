# ADR 0041 首阶段源码盘点优先，DOM 只做核验与补采

- 状态：已取代
- 日期：2026-11-30
- 取代：[ADR 0040](0040-ui-element-state-inventory.md)
- 被取代：[ADR 0096](0096-single-stage-browser-use-ui-recording.md)
- 关联：[ADR 0033](0033-software-repository-ui-element-library.md)、[ADR 0039](0039-requirement-driven-ui-element-checklist.md)

## 背景

ADR 0040 把首阶段收缩成“用源码定页面、用浏览器从零扫整页”。真实运行暴露了两个问题：源码只参与页面计划，登录页、菜单、行操作和大部分表单控件都没有进入产物；浏览器则把容器、图标按钮和整段弹窗文本当成控件，产生大量无名称、无定位、重复的记录。

UI 元素的主要事实在源码里：路由、菜单、登录表单、页面模板、表格列、弹窗标题、显示条件和交互目标都可以静态读出。测试环境 DOM 更适合验证这些事实在本次运行中是否真实存在、可见、唯一和可操作，并补充源码无法静态确定的动态列、懒加载组件和运行时按钮。首阶段应恢复“源码为主体、DOM 为验证和补采”的分层。

## 决策

- 功能用例负责圈定检查范围：哪些页面、流程、弹窗和验证目的地需要盘点；不按需求目标逐条做名称匹配。
- 首阶段先由 `mtx-extract-ui-test-surface` 从冻结源码和正式功能用例生成 `ui_test_surface/1.0`，包含 `app`、登录页、页面、容器、控件、反馈、交互和检查覆盖。登录页和进入目标页面的菜单、行操作、页签属于盘点内容，不再只当作浏览器动作。
- 再由 `mtx-verify-ui-surface` 在测试环境中按源码页面/容器逐个核验：源码控件是否存在、可见、可访问名称和命中数量；只补采源码没有覆盖且运行时真实存在、可定位的控件。
- 源码控件增加 `verification`：`confirmed`、`ambiguous`、`missing` 或 `not_checked`。运行时确认的定位追加到 `locatorCandidates`，使用 `evidenceType: "runtime"` 和 `runtimeEvidenceRef`。
- 顶层增加 `runtimeVerification`，记录每个 scope 的到达情况、耗时、源码控件核验统计、运行时补充控件和证据。源码有、运行时没有的控件必须保留并标记，不能静默删除。
- 首阶段产物仍使用 `ui_test_surface/1.0`，不新建页面盘点契约；下游 UI 场景设计继续消费 `pages / containers / controls / interactions`。材料驱动路径同样冻结正式功能用例。
- `ui_surface` 候选可以正常采用并继续生成下一阶段。撤销 ADR 0040 的“仅查看”限制。
- 移除 `ui_page_inventory/1.0`、`mtx-inventory-ui-pages` 和旧 checklist 的生成与校验路径；Studio 保留 `ui_element_checklist/1.0` 历史候选的只读展示。

## 后果

- 首阶段源码分析成为主要工作量，DOM 核验只访问源码声明的页面和容器；登录、导航和页面控件在同一份产物中可见。
- 运行时补充控件单独记录，不冒充源码事实；未核验和缺失的数量直接可见。
- 控制面、AI Worker 和 Studio 需要同时更新；旧的 page inventory 候选不再生成，历史 checklist 候选保持可读。
