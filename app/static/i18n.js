"use strict";
// Translate only UI-owned text. Company names, research and template bodies stay intact.
const I18n = (() => {
  const zh = {
    "Public research snapshot": "真实采集快照",
    "Real collected results, not a live search. New AI research needs your API key; LinkedIn searches need your login. No company affiliation is implied.": "这里展示实际采集的历史结果。重新使用 AI 研究需要自己的密钥，LinkedIn 搜索需要登录。本演示与相关公司无隶属或合作关系。",
    "Restore collected snapshot": "恢复采集快照",
    "Restore the original collected results? Edits to this research example will be replaced; your other brands will be kept.": "恢复原始采集结果？本演示中的修改会被替换，其他品牌的数据会保留。",
    "Review the brand facts collected from Manutan's public website. This independent product example does not represent Manutan or claim customer relationships.": "查看从 Manutan 官网实际采集的品牌事实。这是独立功能展示，不代表该品牌，也不声称与名单中的公司存在客户关系。",
    "Filter the actual French registry results by industry, size and district. The researched shortlist is also included. Pull company pool performs a new registry query, not a replay.": "按行业、员工数和巴黎各区筛选真实企业登记结果，名单也包含已重点研究的公司。点击拉取会重新查询官方登记。",
    "These business roles were found through public web research. Source links open the actual pages; they were not verified through a logged-in LinkedIn session. Missing roles remain unresolved.": "这些职位通过实际公开网页搜索找到，来源链接可打开原始页面。尚未通过登录 LinkedIn 核实当前在职情况，未找到的角色会保留为信息缺口。",
    "Open a company to inspect sourced facts, information gaps, actual search records and model judgements. Assessment was run on the collected evidence. A new assessment requires your API key.": "展开公司查看有来源的事实、信息缺口、实际搜索记录和模型判断。评估已使用查到的证据执行；重新评估需要配置自己的 API key。",
    "Review illustrative outreach drafts filled with collected company and contact details. Templates are examples, not company statements, and no messages have been sent. Exports retain source links and the snapshot notice.": "查看以实际公司和联系人资料填入的外联草稿。模板是示例，不是公司的对外声明，也没有发送过消息。导出会保留来源链接和快照说明。",
    "Illustrative exclusions (no customer claim)": "排除名单示例（不代表已有客户）",
    "Public role source; LinkedIn not checked": "公开职位来源；尚未核实 LinkedIn",
    "These are saved research results. To run a new search or assessment, configure your own AI API key. Nothing has been refreshed.": "当前显示的是已保存的研究结果。重新搜索或评估前，请配置自己的 AI API key；本次没有刷新数据。",

    "Try demo": "体验 Demo",
    "Offline demo": "离线 Demo",
    "Reset demo": "重置 Demo",
    "Use my own data": "使用自己的数据",
    "Continue": "继续",
    "Demo source card": "Demo 来源卡片",
    "Fictional data. AI and LinkedIn actions replay local scenarios. No API key, login or usage charges.": "所有内容均为虚构。AI 与 LinkedIn 操作重放本地场景，无需密钥或登录，也不产生费用。",
    "Reset all demo edits? Your other brands will be kept.": "重置 Demo 中的全部修改？其他品牌的数据会保留。",
    "A fictional workplace subscription brand is ready. Review its offer and facts, then explore the target companies.": "这里已准备好一个虚构的办公设备订阅品牌。先了解产品和品牌事实，再查看它准备开发的目标公司。",
    "Filter ten fictional companies and see one existing client excluded. Pull company pool replays the local list with your filters; Contacts (LinkedIn) can search your selection.": "公司池中有十家虚构公司，其中一家作为已有客户排除。可以筛选或勾选公司；拉取操作会按条件重放本地名单，再到“联系人（LinkedIn）”体验搜索。",
    "Review seven fictional contacts, search the remaining company or use web fill-in on an unresolved result. All searches are offline simulations.": "已有七位虚构联系人可供查看。可以搜索尚未处理的公司，或对未找到的结果使用网页补充；这些操作均为离线模拟。",
    "Compare A, B and C scenarios, open a row to inspect evidence, and replay enrichment or assessment. Ratings are preset demo outcomes. Export the priority report or continue to outreach.": "比较 A、B、C 三种机会，展开公司查看模拟证据，并体验补充资料和评估。评级来自预设场景。可导出优先级报告，再到“外联与导出”准备文案。",
    "Open Personas & templates, edit a message and inspect filled-in company outreach. Export creates real Excel and Markdown files clearly marked as fictional demo material.": "展开“角色与模板”编辑文案，再查看各家公司填入变量后的内容。导出会生成真实可用的 Excel 和 Markdown 文件，并明确标注内容为虚构 Demo。",
    "Explore Company pool": "前往公司池",
    "Explore Contacts (LinkedIn)": "前往联系人（LinkedIn）",
    "Explore Lead prioritisation": "前往线索优先级",
    "Explore Outreach & export": "前往外联与导出",
    "Back to Brand": "返回品牌",

    "Delete":"删除", "+ Date":"＋日期", "Persona":"目标角色", "First name":"名", "Last name":"姓", "Body":"正文", "Note (optional)":"备注（可选）", "Message to send once they accept":"对方接受邀请后发送的消息", "Follow-up email":"跟进邮件", "Connection":"好友邀请", "Connection request + after acceptance":"好友邀请与后续消息", "Insert variable…":"插入变量…", "+ New variable / link…":"＋新建变量／链接…", "Custom":"自定义", "Double-click to edit":"双击编辑", "No company with a contact in ② yet.":"② 中暂无已有联系人的公司。", "Choose a persona first":"请先选择目标角色", "The list is empty":"名单为空", "Removed":"已移除", "Error":"错误", "✗ Not found":"✗ 未找到", "(empty)":"（空）", "(inference)":"（推断）", "Strongest positive":"最强优势", "Main risk / gap":"主要风险／信息缺口", "Next action":"下一步行动", "Borderline":"临界情况", "Date check (code)":"日期检查", "Facts used in the assessment":"评估引用的事实", "Not enriched yet.":"尚未补充资料。", "Rejected namesakes":"已排除的同名公司", "Confirmed current on LinkedIn in ②":"已在②通过 LinkedIn 确认在职", "(not a target role)":"（非目标角色）", "Found by contact enrichment:":"联系人补充结果：", "No named contact found.":"未找到具名联系人。", "Enrichment":"补充资料", "Prompts & outputs":"提示词与输出", "Re-enrich this lead":"重新补充此线索", "Searches the model ran":"模型执行的搜索", "Output format (JSON schema)":"输出格式（JSON schema）", "Commercial potential":"商业潜力", "Switching opportunity":"更换机会", "Buying timing":"采购时机", "Data confidence":"数据可信度", "None selected = all sectors":"不选择表示所有行业", "French department codes, comma-separated. Empty = all of France.":"法国省份代码，用逗号分隔；留空表示法国全境。", "Two-digit NAF divisions to remove from the results, comma-separated.":"从结果中排除的两位 NAF 行业代码，用逗号分隔。", "Unchecked: independent SMEs (PME) only. Checked: subsidiaries of large groups too.":"不勾选时仅包含独立中小企业；勾选后也包含大集团子公司。", "Official French company register":"法国官方企业登记", "Select the companies shown":"选择当前显示的公司", "Top to bottom = search priority; keywords are searched together with OR":"从上到下为搜索优先级；关键词以“或”组合搜索。", "Most LinkedIn pages opened in one run":"单次任务最多打开的 LinkedIn 页面数", "LinkedIn keywords, comma-separated":"LinkedIn 关键词，用逗号分隔", "Delete this variable":"删除此变量", "Planned send date (optional)":"计划发送日期（可选）", "Remove date":"移除日期", "Optional: pick a planned send date":"可选：设置计划发送日期", "Template used for this step":"此步骤使用的模板",
    "Brand":"品牌", "Campaign":"批次", "New brand":"新建品牌", "New":"新建", "? Guide":"使用指南", "Guide":"使用指南", "Edit":"编辑", "Restore default":"恢复默认", "Guide saved":"使用指南已保存", "Default guide restored":"已恢复默认使用指南", "Discard your changes to the guide?":"放弃对使用指南的修改？", "Restore the default guide? Your edited version will be deleted.":"恢复默认使用指南？你修改过的版本会被删除。","Settings":"设置", "Language":"界面语言", "Close":"关闭", "Cancel":"取消", "Create":"创建", "Save":"保存", "Brand name":"品牌名称",
    "① Company pool":"① 公司池", "② Contacts (LinkedIn)":"② 联系人（LinkedIn）", "③ Outreach & export":"③ 外联与导出", "④ Lead prioritisation":"④ 线索优先级",
    "Brand profile":"品牌资料", "Sample data":"示例数据", "Name":"名称", "Website":"网站", "Draft from website (AI)":"从官网起草（AI）", "What it sells, and to whom":"产品及目标客户", "Facts the AI may cite, one per line: S1 | fact | source URL":"AI 可引用的事实，每行：S1 | 事实 | 来源网址", "Customer types, one per line: Type: size unit":"客户类型，每行：类型：规模单位", "Current supplier is called":"现有供应商称谓", "Current solution is called":"现有方案称谓", "Who decides on":"采购决策事项", "Solution examples a page might mention":"网页中可能出现的方案名称", "Trigger events":"采购触发事件", "Preferred sources":"优先来源", "Ignore when matching names":"名称匹配时忽略", "Decision makers by customer type":"各客户类型的决策人", "Assessment criteria (four dimensions)":"评估标准（四个维度）", "Tier definitions":"分档规则", "Drafted personas to add, one per line: Name: keyword, keyword":"待添加的目标角色，每行：名称：关键词，关键词", "Research & assessment settings":"研究与评估配置",
    "Pull a large company pool":"公司来源与拉取条件", "Employees":"员工数", "Sectors":"行业大类", "Departments":"法国省份代码", "Exclude divisions":"排除行业代码", "Include group subsidiaries":"包含集团子公司", "Pull company pool":"拉取公司池", "Import companies…":"导入公司…", "Existing clients (excluded)":"已有客户（排除）", "Import list file…":"导入客户名单…", "Add to list":"追加名单", "Replace the whole list":"替换整个名单", "View / paste":"查看／粘贴", "Import pasted list":"导入粘贴的名单", "Filter":"筛选", "Industry":"行业", "District":"区", "Other":"其他", "Head office in the target area only":"仅保留总部位于目标地区的公司", "Search by name":"按名称搜索", "Sort":"排序", "Recommended":"推荐", "Employees, largest first":"员工数从多到少", "Clear selection":"清除选择", "Company":"公司", "Address":"地址", "Contact":"联系人", "Show more":"显示更多", "No company pool yet. Tick employee ranges and click \"Pull company pool\".":"暂无公司。展开拉取条件，或导入公司名单。",
    "Personas":"目标角色", "+ New persona":"＋新建角色", "Find contacts on LinkedIn":"在 LinkedIn 查找联系人", "Which":"范围", "Filtered in ①":"① 中筛选的公司", "Selected in ①":"① 中勾选的公司", "Mode":"模式", "Stop at":"达到", "with a contact":"家公司有联系人后停止", "All ·":"全部 ·", "per batch":"家／批", "Max":"最多", "pages":"页", "Search LinkedIn":"搜索 LinkedIn", "With a contact":"已有联系人", "Columns":"显示列", "No company with a contact yet.":"暂无已找到联系人的公司。", "Not found on LinkedIn":"LinkedIn 未找到", "Select all":"全选", "Fill in selected with web search":"通过网页搜索补充所选公司", "Result":"结果", "Add manually":"手动添加", "Full name":"姓名", "Job title":"职位", "Make primary":"设为首要联系人", "Remove":"移除", "Restore":"恢复", "Not searched yet":"尚未搜索", "Name not searchable":"名称无法搜索", "No one in a target role":"未找到目标角色", "Not on the web either":"网页搜索也未找到", "Not searched":"未搜索",
    "Personas & templates":"角色与模板", "Import templates…":"导入模板…", "Import templates":"导入模板", "Choose file…":"选择文件…", "Detect templates":"识别模板", "Import selected":"导入所选模板", "Variables":"模板变量", "Contacts & emails by company":"各公司的联系人与邮件", "Export":"导出", "Export Excel":"导出 Excel", "Export report (.md)":"导出报告（.md）", "Open export folder":"打开导出文件夹", "Filled per contact":"按联系人自动填入", "+ Add variable":"＋添加变量", "New variable name":"新变量名称", "Value":"值", "No template yet":"暂无模板", "Collapse":"收起", "Expand":"展开", "Copy":"复制", "Subject":"主题", "Email":"邮件", "Email 1":"首封邮件", "Follow-up":"跟进邮件", "Connection request":"好友邀请", "After acceptance":"接受邀请后的消息", "None yet":"暂无", "No personas yet. Add one in ②.":"暂无角色，请先在②中添加。",
    "Lead list":"线索名单", "Company pool (from ②)":"公司池（来自②）", "Enrich accounts (AI)":"补充公司资料（AI）", "Assess & prioritise (AI)":"评估并排序（AI）", "Re-assess & prioritise (AI)":"重新评估并排序（AI）", "Enrich contacts":"补充联系人", "Prompts:":"提示词：", "Assess":"评估", "Prioritise":"排序", "Import leads":"导入线索", "Export report (.md + .xlsx)":"导出报告（.md + .xlsx）", "Use pasted table":"使用粘贴的表格", "Choose file (.xlsx / .csv)":"选择文件（.xlsx / .csv）", "Restore the saved lead list":"恢复已保存的线索名单", "Criteria":"评估标准", "Save criteria":"保存标准", "Facts the AI may cite":"AI 可引用的事实", "Fact":"事实", "Source URL":"来源网址", "+ Add fact":"+ 添加事实", "Move up":"上移", "Move down":"下移", "Decision makers (used by Enrich contacts)":"决策人（补充联系人时使用）", "Criteria changed — results are from the old version":"标准已修改，当前结果仍是旧标准", "Save the criteria first":"请先保存标准", "Saved. Check the criteria in ④.":"已保存。请到 ④ 检查评估标准。", "Tier":"分档", "Size / vendor":"规模／供应商", "Potential":"商业潜力", "Switching":"更换机会", "Timing":"采购时机", "ICP fit":"客户匹配度", "Confidence":"可信度", "Status":"状态", "Identity":"身份核实", "Four dimensions":"四个维度", "Not enriched":"尚未补充资料", "✓ Verified":"✓ 已核实", "Possible":"可能匹配", "No match":"无匹配", "Not assessed yet.":"尚未评估。", "Strong":"强", "Moderate":"中等", "Weak":"弱", "Unknown":"未知", "High":"高", "Medium":"中", "Low":"低", "Ready":"可联系", "Needs contact":"待补联系人", "Needs research":"待研究",
    "Stop":"停止", "Log":"日志", "Location":"地点", "Head office":"总部", "Sites":"营业点", "Found via":"发现渠道", "Source":"来源", "Profile":"个人主页", "Manual":"手动", "Web":"网页", "Web → LinkedIn":"网页 → LinkedIn", "✓ Source checked":"✓ 来源已核查", "✎ Manual":"✎ 手动录入", "~ Source mismatch":"～来源不匹配", "— No source":"— 无来源", "✓ Current":"✓ 当前在职", "✎ Confirmed by you":"✎ 已手动确认", "Not checked on LinkedIn":"尚未在 LinkedIn 核实", "In the target area":"位于目标地区", "None selected":"未选择", "All enriched":"资料已全部补充", "Saved":"已保存",
    "Agriculture":"农业", "Mining":"采矿", "Manufacturing":"制造业", "Energy":"能源", "Water & waste":"水务与废弃物", "Construction":"建筑业", "Retail & wholesale":"零售与批发", "Transport & logistics":"交通与物流", "Hotels & restaurants":"酒店与餐饮", "Information & communication":"信息与通信", "Finance & insurance":"金融与保险", "Real estate":"房地产", "Professional & scientific services":"专业与科技服务", "Admin & support services":"行政与支持服务", "Public administration":"公共行政", "Education":"教育", "Health & social work":"医疗与社会服务", "Arts & recreation":"艺术与娱乐", "Other services":"其他服务",
    "Publishing":"出版", "Film / music production":"影视／音乐制作", "Broadcasting":"广播电视", "Telecommunications":"电信", "Software / IT services":"软件／IT 服务", "Information services":"信息服务", "Financial services":"金融服务", "Insurance":"保险", "Brokerage / asset management":"经纪／资产管理"
  };
  let language = "en";
  const tracked = [];
  const dynamic = new Map();
  const attributes = new WeakMap();
  function t(s) { return language === "zh" ? (zh[s] || s) : s; }
  function text(el, source) {
    dynamic.set(el, String(source));
    el.textContent = format(String(source));
  }
  function format(s) {
    if (language !== "zh") return s;
    if (zh[s]) return zh[s];
    const patterns = [
      [/^Collected: (.*)$/, "原始快照采集于：$1"],
      [/^With a contact (.*)$/, "已有联系人 $1"], [/^AI cost ≈ (.*)$/, "AI 费用 ≈ $1"],
      [/^Last update (.*?) · (.*?) companies(.*)$/, "更新于 $1 · $2 家公司$3"],
      [/^(.*?) on the list · (.*?) in this pool$/, "名单 $1 家 · 当前池中 $2 家"],
      [/^(.*?) existing clients left out$/, "$1 家已有客户已排除"],
      [/^(.*?) selected$/, "已选择 $1"], [/^Show more \((.*?) left\)$/, "显示更多（剩余 $1）"],
      [/^Enrich accounts \(AI\)(.*)$/, "补充公司资料（AI）$1"], [/^Enrich contacts · (.*)$/, "补充联系人 · $1"],
      [/^\((.*?) unsearched\)$/, "（$1 家未搜索）"], [/^(.*?) personas?$/, "$1 个角色"]
    ];
    for (const [re, replacement] of patterns) if (re.test(s)) return s.replace(re, replacement);
    return s;
  }
  function capture() {
    const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    while (walk.nextNode()) {
      const node = walk.currentNode, key = node.data.trim();
      if (zh[key] && !node.parentElement.closest('script, textarea')) tracked.push({node, source: node.data, key});
    }
    document.querySelectorAll('[title], [placeholder]').forEach(el => {
      for (const attr of ['title', 'placeholder']) {
        const source = el.getAttribute(attr);
        if (source && zh[source]) tracked.push({el, attr, source});
      }
    });
  }
  function apply(root = document) {
    for (const el of dynamic.keys()) if (!el.isConnected) dynamic.delete(el);
    root.querySelectorAll('[data-i18n]').forEach(el => {
      const next = t(el.dataset.i18n);
      if (el.textContent !== next) el.textContent = next;
    });
    root.querySelectorAll('[title], [placeholder], optgroup[label]').forEach(el => {
      let sources = attributes.get(el);
      if (!sources) { sources = {}; attributes.set(el, sources); }
      for (const attr of ['title', 'placeholder', 'label']) {
        const current = el.getAttribute(attr);
        const old = sources[attr];
        if (current && zh[current]) sources[attr] = current;
        else if (old && current !== old && current !== zh[old]) delete sources[attr];
        if (sources[attr]) {
          const next = t(sources[attr]);
          if (current !== next) el.setAttribute(attr, next);
        }
      }
    });
  }
  function setLanguage(value) {
    language = value === 'zh' ? 'zh' : 'en';
    document.documentElement.lang = language === 'zh' ? 'zh-CN' : 'en';
    for (const item of tracked) {
      if (item.node?.isConnected) item.node.data = item.source.replace(item.key, t(item.key));
      else if (item.el?.isConnected) item.el.setAttribute(item.attr, t(item.source));
    }
    for (const [el, source] of dynamic) {
      if (el.isConnected) el.textContent = format(source); else dynamic.delete(el);
    }
    apply();
  }
  capture();
  new MutationObserver(() => apply()).observe(document.body, {childList: true, subtree: true});
  return {t, text, setLanguage, get language() { return language; }};
})();
