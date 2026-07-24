// 预置事件模板，点击后复用固定事件 ID（重复则由后端返回已有任务）
let 当前任务 = null;
let 当前标签 = "待处理";
let 当前汇总报告 = null;
let 是否正在提交操作 = false;

// ---------- 侧栏状态筛选 ----------
function 切换标签(标签) {
  当前标签 = 标签;
  document.getElementById("状态选择器").value = 标签;
  渲染事件列表();
}

// ---------- 事件列表刷新 ----------
async function 渲染事件列表() {
  const 列表 = document.getElementById("事件列表");
  列表.replaceChildren();
  const 参数 = new URLSearchParams({ tab: 当前标签 });
  if (document.getElementById("我负责筛选").checked) {
    参数.set("scope", "mine");
    参数.set("operator", 获取当前操作人());
  }
  const 响应 = await fetch("/api/events?" + 参数.toString());
  const 任务列表 = await 响应.json();
  if (任务列表.length === 0) {
    if (当前标签 === "待处理") {
      // 无进行中任务时显示暂无待处理事件，请上传 JSON 或重启服务
      const 空提示 = document.createElement("p");
      空提示.textContent = "暂无待处理事件，请上传 JSON 或重启服务";
      空提示.className = "侧栏说明";
      列表.append(空提示);
    } else {
      const 空提示 = document.createElement("p");
      空提示.textContent = "暂无已完成的事件。";
      空提示.className = "侧栏说明";
      列表.append(空提示);
    }
    return;
  }
  任务列表.forEach(任务 => {
    const 按钮 = document.createElement("button");
    按钮.className = "事件按钮";
    const 标题 = document.createElement("strong");
    const 描述 = document.createElement("small");
    const 负责人 = document.createElement("small");
    标题.textContent = 任务["事件类型"];
    描述.textContent = 任务["事件描述"];
    负责人.textContent = "负责人：" + (任务["当前负责人"] || "值班分析员");
    按钮.append(标题, 描述, 负责人);
    按钮.addEventListener("click", () => 打开已有任务(任务["任务ID"]));
    列表.append(按钮);
  });
}

// ---------- 打开已有任务 ----------
async function 打开已有任务(任务ID) {
  const 研判模式 = document.getElementById("研判模式").value;
  // 如果是智能模式，先显示加载占位再开始
  if (研判模式 === "智能模式") {
    显示智能加载中(null);
  }
  设置提示("正在载入任务…");
  try {
    await 读取并渲染任务(任务ID);
    设置提示("所有操作只调用本地 JSON API，不会执行真实处置。");
  } catch (错误) {
    设置提示("无法载入任务：" + 错误.message, true);
  }
}

// ---------- 创建并展示任务 ----------
async function 创建并展示任务(事件) {
  const 研判模式 = document.getElementById("研判模式").value;

  // 智能模式：先显示加载占位
  if (研判模式 === "智能模式") {
    显示智能加载中(事件);
  }

  设置提示("正在进行" + 研判模式 + "研判…");
  // 禁用事件列表，防止重复点击
  document.getElementById("事件列表").style.pointerEvents = "none";

  try {
    const 响应 = await fetch("/api/events?analysis_mode=" + encodeURIComponent(研判模式), {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(事件)
    });
    const 数据 = await 读取JSON响应(响应);
    当前任务 = 数据["任务报告"];
    await 读取并渲染任务(当前任务["任务ID"]);
    // 刷新待处理列表
    切换标签("待处理");
  } catch (错误) {
    // 事件 ID 重复 → 清除加载状态，搜索已有任务
    if (错误.message && 错误.message.indexOf("已存在") !== -1) {
      // 清除可能残留的智能模式加载占位
      清空右侧详情();
      设置提示("该事件已存在，正在加载已有任务…");
      try {
        const 列表响应 = await fetch("/api/events?tab=待处理");
        const 任务列表 = await 列表响应.json();
        const 匹配 = 任务列表.find(t => t["事件ID"] === 事件["事件ID"]);
        if (匹配) {
          await 打开已有任务(匹配["任务ID"]);
          return;
        }
        // 也检查已处理列表
        const 已处理响应 = await fetch("/api/events?tab=已处理");
        const 已处理列表 = await 已处理响应.json();
        const 匹配2 = 已处理列表.find(t => t["事件ID"] === 事件["事件ID"]);
        if (匹配2) {
          await 打开已有任务(匹配2["任务ID"]);
          return;
        }
      } catch (e) {}
      设置提示("该事件已存在，但不在当前列表中。请修改事件 ID 后重新提交。", true);
    } else {
      设置提示("无法创建任务：" + 错误.message, true);
    }
  } finally {
    document.getElementById("事件列表").style.pointerEvents = "";
  }
}

// ---------- 读取并渲染任务详情 ----------
async function 读取并渲染任务(任务ID) {
  清除汇总报告预览();
  const 响应 = await fetch("/api/events/" + 任务ID);
  const 数据 = await 读取JSON响应(响应);
  当前任务 = 数据["任务报告"];
  渲染任务详情(数据);
}

// ---------- 渲染详情区域 ----------
function 渲染任务详情(数据) {
  const 事件 = 数据["事件"];
  const 研判 = 数据["研判结果"] || {};
  const 审计 = 数据["审计信息"];
  const 任务报告 = 数据["任务报告"];
  const 研判失败原因 = 任务报告["研判失败原因"] || "";
  document.getElementById("事件标题").textContent = 事件["事件类型"];
  document.getElementById("状态标识").textContent = 任务报告["任务状态"];
  document.getElementById("模式标识").textContent = "实际：" + (审计["研判来源"] || "未知");
  填充概览(事件, 任务报告, 研判);
  document.getElementById("研判结论").textContent = 研判["研判结论"] || 任务报告["研判失败原因"] || "等待研判结果。";
  填充列表("证据列表", 研判["证据摘要"] || 事件["证据"]);
  填充列表("建议列表", 研判["处置建议"] || ["请等待本地研判完成。"]);
  渲染RAG研判依据(数据["RAG研判依据"]);
  渲染审批记录(数据["审批记录"] || []);
  渲染协作信息(数据["协作信息"] || {});

  // 仅"待人工审批"状态显示审批按钮
  const 任务状态 = 任务报告["任务状态"];
  const 协作信息 = 数据["协作信息"] || {};
  const 可处置 = 获取当前操作人() === "系统管理员" || 获取当前操作人() === 协作信息["当前负责人"];
  document.querySelector(".审批区").style.display = 任务状态 === "待人工审批" && 可处置 ? "" : "none";
  const 可重新智能研判 = 任务状态 === "研判失败、待人工处理" || 任务状态 === "待人工审批";
  const 是RAG未覆盖 = 研判失败原因.includes("本地 RAG 攻击卡未覆盖");
  document.getElementById("重新智能研判区").hidden = !(可重新智能研判 && 可处置 && !是RAG未覆盖);
  设置提示(是RAG未覆盖 ? "当前事件没有已审核的 RAG 攻击卡，已转人工处理。" : "所有操作只调用本地 JSON API，不会执行真实处置。");
}

// 使用安全 DOM 节点渲染已保存的攻击卡依据，不读取本地文件或重新检索。
function 渲染RAG研判依据(依据) {
  const 安全依据 = 依据 || { "说明": "暂无 RAG 研判依据", "攻击卡": [], "风险变化依据": [] };
  const 攻击卡列表 = document.getElementById("RAG攻击卡依据");
  document.getElementById("RAG依据说明").textContent = 安全依据["说明"] || "暂无 RAG 研判依据";
  填充列表("风险变化依据", 安全依据["风险变化依据"] || ["暂无风险变化依据。"]);
  攻击卡列表.replaceChildren();
  const 卡片数组 = Array.isArray(安全依据["攻击卡"]) ? 安全依据["攻击卡"] : [];
  if (卡片数组.length === 0) {
    const 空提示 = document.createElement("p");
    空提示.className = "RAG空提示";
    空提示.textContent = "暂无匹配攻击卡。";
    攻击卡列表.append(空提示);
    return;
  }
  卡片数组.forEach((卡片) => {
    const 容器 = document.createElement("article");
    容器.className = "RAG攻击卡";
    const 标题 = document.createElement("h4");
    标题.textContent = (卡片["卡片编号"] || "未知卡片") + "｜" + (卡片["攻击名称"] || "攻击名称未知");
    容器.append(标题);
    追加RAG字段(容器, "命中证据", 卡片["命中证据"]);
    追加RAG字段(容器, "攻击技术", 卡片["攻击技术"]);
    追加RAG字段(容器, "基准风险等级", 卡片["基准风险等级"] ? [卡片["基准风险等级"]] : []);
    追加RAG字段(容器, "风险升级条件", 卡片["风险升级条件"]);
    追加RAG字段(容器, "风险降级条件", 卡片["风险降级条件"]);
    追加RAG字段(容器, "建议处置", 卡片["建议处置"]);
    容器.append(创建官方来源折叠区(卡片["官方来源"]));
    攻击卡列表.append(容器);
  });
}

// 在攻击卡中追加一组标签和只读文本列表。
function 追加RAG字段(容器, 标签, 值列表) {
  const 字段区 = document.createElement("section");
  字段区.className = "RAG字段";
  const 标题 = document.createElement("strong");
  标题.textContent = 标签;
  const 内容 = document.createElement("p");
  const 安全列表 = Array.isArray(值列表) ? 值列表.filter(Boolean) : [];
  内容.textContent = 安全列表.length ? 安全列表.join("；") : "无";
  字段区.append(标题, 内容);
  容器.append(字段区);
}

// 创建默认折叠的官方来源列表，仅在存在固定 URL 时创建外链。
function 创建官方来源折叠区(来源列表) {
  const 折叠区 = document.createElement("details");
  折叠区.className = "RAG来源折叠";
  const 标题 = document.createElement("summary");
  标题.textContent = "官方来源";
  折叠区.append(标题);
  const 列表 = document.createElement("ul");
  const 安全来源 = Array.isArray(来源列表) ? 来源列表 : [];
  if (安全来源.length === 0) {
    const 条目 = document.createElement("li");
    条目.textContent = "暂无可展示的官方来源。";
    列表.append(条目);
  }
  安全来源.forEach((来源) => {
    const 条目 = document.createElement("li");
    const 描述 = (来源["来源机构"] || "未知机构") + " " + (来源["文档版本"] || "未知版本") + "｜" + (来源["定位说明"] || "未提供定位说明");
    if (来源["固定URL"]) {
      const 链接 = document.createElement("a");
      链接.href = 来源["固定URL"];
      链接.target = "_blank";
      链接.rel = "noreferrer";
      链接.textContent = 描述;
      条目.append(链接);
    } else {
      条目.textContent = 描述;
    }
    列表.append(条目);
  });
  折叠区.append(列表);
  return 折叠区;
}

// ---------- 智能模式加载占位 ----------
function 显示智能加载中(事件) {
  if (事件) {
    document.getElementById("事件标题").textContent = 事件["事件类型"] || "智能模式研判中";
    document.getElementById("状态标识").textContent = "模型分析中";
    填充概览(事件, { "任务状态": "模型分析中" }, {});
  } else {
    document.getElementById("事件标题").textContent = "智能模式研判中";
    document.getElementById("状态标识").textContent = "模型分析中";
  }
  const 研判结论 = document.getElementById("研判结论");
  const 加载图标 = document.createElement("span");
  加载图标.className = "加载旋转";
  研判结论.replaceChildren(加载图标, document.createTextNode(" 正在调用模型分析，请稍候…"));
  渲染骨架占位("证据列表", "60%");
  渲染骨架占位("建议列表", "70%");
  渲染RAG研判依据(null);
  document.querySelector(".审批区").style.display = "none";
  document.getElementById("重新智能研判区").hidden = true;
}

// ---------- 模式切换：清空右侧 ----------
function 清空右侧详情() {
  当前任务 = null;
  document.getElementById("事件标题").textContent = "请选择一个事件";
  document.getElementById("状态标识").textContent = "等待操作";
  document.getElementById("研判结论").textContent = "请选择左侧事件或上传 JSON 开始研判。";
  document.getElementById("事件概览").replaceChildren();
  document.getElementById("证据列表").replaceChildren();
  document.getElementById("建议列表").replaceChildren();
  渲染RAG研判依据(null);
  document.getElementById("审批记录").replaceChildren();
  document.getElementById("协作概要").replaceChildren();
  document.getElementById("协作记录").replaceChildren();
  document.getElementById("改派区").hidden = true;
  document.getElementById("处置结果编辑区").hidden = true;
  document.querySelector(".审批区").style.display = "none";
  document.getElementById("重新智能研判区").hidden = true;
}

// ---------- 审批记录 ----------
function 渲染审批记录(记录列表) {
  const 列表 = document.getElementById("审批记录");
  列表.replaceChildren();
  if (记录列表.length === 0) {
    const 空记录 = document.createElement("li");
    空记录.textContent = "暂无审批记录。";
    列表.append(空记录);
    return;
  }
  记录列表.forEach((记录) => {
    const 条目 = document.createElement("li");
    条目.textContent = (记录["审批时间"] || "") + "｜" + (记录["审批人"] || "") + "｜" + (记录["审批操作"] || "") + "｜" + (记录["结果状态"] || "");
    列表.append(条目);
  });
}

// 返回预置身份或经过非空校验的临时昵称。
function 获取当前操作人() {
  const 选择 = document.getElementById("当前操作人选择").value;
  if (选择 !== "临时昵称") return 选择;
  const 昵称 = document.getElementById("临时昵称输入").value.trim();
  if (!昵称) throw new Error("请先输入临时昵称");
  return 昵称;
}

// 按当前身份和后端详情安全渲染负责人、操作区和协作时间线。
function 渲染协作信息(协作信息) {
  const 概要 = document.getElementById("协作概要");
  const 时间线 = document.getElementById("协作记录");
  const 当前负责人 = 协作信息["当前负责人"] || "值班分析员";
  const 当前操作人 = 获取当前操作人();
  const 可管理 = 当前操作人 === "系统管理员" || 当前操作人 === 当前负责人;
  概要.replaceChildren();
  [["当前负责人", 当前负责人], ["当前处置操作人", 协作信息["当前处置操作人"] || "值班分析员"], ["当前处置结果", 协作信息["当前处置结果"] || "暂无"]].forEach(([名称, 内容]) => {
    const 标题 = document.createElement("dt");
    const 值 = document.createElement("dd");
    标题.textContent = 名称;
    值.textContent = 内容;
    概要.append(标题, 值);
  });
  document.getElementById("负责人选择").value = ["值班分析员", "漏洞处理员", "系统管理员"].includes(当前负责人) ? 当前负责人 : "值班分析员";
  document.getElementById("改派区").hidden = !可管理 || ["已关闭", "已拒绝", "已模拟处置", "人工复核"].includes(当前任务["任务状态"]);
  document.getElementById("处置结果编辑区").hidden = !(当前操作人 === "系统管理员" && ["已模拟处置", "人工复核"].includes(当前任务["任务状态"]));
  时间线.replaceChildren();
  const 记录列表 = 协作信息["协作记录"] || [];
  if (记录列表.length === 0) {
    const 空记录 = document.createElement("li");
    空记录.textContent = "暂无协作记录。";
    时间线.append(空记录);
    return;
  }
  记录列表.forEach((记录) => {
    const 条目 = document.createElement("li");
    const 内容 = 记录["内容"] ? "｜" + 记录["内容"] : "";
    const 改派 = 记录["动作类型"] === "改派" ? "｜" + 记录["原负责人"] + " → " + 记录["当前负责人"] : "";
    条目.textContent = 记录["发生时间"] + "｜" + 记录["操作人"] + "｜" + 记录["动作类型"] + 改派 + 内容;
    时间线.append(条目);
  });
}

// 将当前任务改派给页面选择的预置负责人并刷新详情。
async function 提交改派() {
  if (!当前任务) return;
  const 响应 = await fetch("/api/events/" + 当前任务["任务ID"] + "/assignment", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ "当前操作人": 获取当前操作人(), "负责人": document.getElementById("负责人选择").value })
  });
  const 数据 = await 读取JSON响应(响应);
  当前任务 = 数据["任务报告"];
  渲染任务详情(数据);
  await 渲染事件列表();
}

// 为当前任务追加不可编辑的跟进备注并刷新时间线。
async function 提交跟进备注() {
  if (!当前任务) return;
  const 输入 = document.getElementById("备注输入");
  const 响应 = await fetch("/api/events/" + 当前任务["任务ID"] + "/notes", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ "当前操作人": 获取当前操作人(), "备注内容": 输入.value.trim() })
  });
  const 数据 = await 读取JSON响应(响应);
  输入.value = "";
  当前任务 = 数据["任务报告"];
  渲染任务详情(数据);
  await 渲染事件列表();
}

// 仅系统管理员以既有两种处置方式覆盖已处置事件的当前结果。
async function 修改处置方式(处置操作) {
  if (!当前任务) return;
  const 响应 = await fetch("/api/events/" + 当前任务["任务ID"] + "/disposition-result", {
    method: "PUT", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ "当前操作人": 获取当前操作人(), "处置操作": 处置操作 })
  });
  const 数据 = await 读取JSON响应(响应);
  当前任务 = 数据["任务报告"];
  渲染任务详情(数据);
}

// ---------- 概览填充 ----------
function 填充概览(事件, 任务, 研判) {
  const 概览 = document.getElementById("事件概览");
  const 风险等级 = 研判["风险等级"] || 事件["风险等级"] || "";
  const 条目 = [["事件描述", 事件["事件描述"]], ["风险等级", 风险等级], ["发生时间", 事件["发生时间"]], ["任务状态", 任务["任务状态"]], ["来源", 事件["来源"]]];
  概览.replaceChildren();
  条目.forEach(([名称, 内容]) => {
    const 标题 = document.createElement("dt");
    const 值 = document.createElement("dd");
    标题.textContent = 名称;
    值.textContent = 内容;
    概览.append(标题, 值);
  });
}

// ---------- 列表填充 ----------
function 填充列表(区域ID, 内容列表) {
  const 列表 = document.getElementById(区域ID);
  列表.replaceChildren();
  内容列表.forEach((内容) => {
    const 条目 = document.createElement("li");
    条目.textContent = 内容;
    列表.append(条目);
  });
}

// 为智能研判等待状态创建不含 HTML 字符串的骨架占位节点。
function 渲染骨架占位(区域ID, 第二项宽度) {
  const 列表 = document.getElementById(区域ID);
  const 第一项 = document.createElement("li");
  const 第二项 = document.createElement("li");
  第一项.className = "骨架占位";
  第二项.className = "骨架占位";
  第二项.style.width = 第二项宽度;
  列表.replaceChildren(第一项, 第二项);
}

// ---------- 提交审批 ----------
async function 提交审批(审批操作) {
  if (!当前任务) { 设置提示("请先选择一个事件。", true); return; }
  try {
    const 响应 = await fetch("/api/events/" + 当前任务["任务ID"] + "/approval", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ "事件ID": 当前任务["事件ID"], "审批操作": 审批操作, "审批人": 获取当前操作人() })
    });
    await 读取JSON响应(响应);
    await 读取并渲染任务(当前任务["任务ID"]);
    // 审批完成后仅刷新当前侧栏，保留用户正在查看的标签。
    await 渲染事件列表();
    设置提示(审批操作 + "已记录为本地演示操作。");
  } catch (错误) {
    设置提示("无法记录审批：" + 错误.message, true);
  }
}

// 定时刷新仅在没有写入请求时更新侧栏，避免覆盖用户正在提交的操作。
function 自动刷新事件列表() {
  if (!是否正在提交操作) 渲染事件列表();
}

// 包装会写入本地数据库的前端请求，并在请求结束后恢复自动刷新。
async function 执行变更请求(操作) {
  是否正在提交操作 = true;
  try {
    await 操作();
  } finally {
    是否正在提交操作 = false;
  }
}

// 由负责人或系统管理员把失败任务重新提交给兼容智能模型。
async function 提交重新智能研判() {
  if (!当前任务) { 设置提示("请先选择一个事件。", true); return; }
  const 按钮 = document.getElementById("重新智能研判按钮");
  const 原按钮文本 = 按钮.textContent;
  按钮.disabled = true;
  按钮.textContent = "重新研判中…";
  设置提示("正在重新提交智能研判，请稍候…");
  try {
    const 响应 = await fetch("/api/events/" + 当前任务["任务ID"] + "/retry-analysis", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ "当前操作人": 获取当前操作人() })
    });
    const 数据 = await 读取JSON响应(响应);
    当前任务 = 数据["任务报告"];
    await 读取并渲染任务(当前任务["任务ID"]);
    await 渲染事件列表();
    设置提示("已重新提交智能研判。");
  } catch (错误) {
    设置提示("重新智能研判失败：" + 错误.message, true);
  } finally {
    按钮.disabled = false;
    按钮.textContent = 原按钮文本;
  }
}

async function 清除事件历史() {
  // 清除非原始演示事件，并在确认后刷新侧栏与详情区域。
  if (!window.confirm("将清除除三条原始演示事件外的全部事件，是否继续？")) return;
  const 响应 = await fetch("/api/events/history", { method: "DELETE" });
  const 数据 = await 读取JSON响应(响应);
  清空右侧详情();
  await 渲染事件列表();
  设置提示("已清除 " + 数据["已清除事件数"] + " 个事件，已保留三条原始演示事件。");
}

// ---------- JSON 上传 ----------
function 读取上传文件(事件) {
  const 文件 = 事件.target.files[0];
  if (!文件) return;
  const 读取器 = new FileReader();
  读取器.onload = () => {
    try { 创建并展示任务(JSON.parse(读取器.result)); } catch (错误) { 设置提示("上传文件不是有效的中文 JSON 事件。", true); }
  };
  读取器.readAsText(文件, "utf-8");
  事件.target.value = "";
}

// ---------- 辅助 ----------
async function 读取JSON响应(响应) {
  const 数据 = await 响应.json();
  if (!响应.ok) {
    let 错误信息 = "本地接口请求失败";
    if (typeof 数据.detail === "object" && 数据.detail !== null) {
      错误信息 = 数据.detail["消息"] || 数据.detail["错误码"] || JSON.stringify(数据.detail);
    } else if (typeof 数据.detail === "string") {
      错误信息 = 数据.detail;
    }
    throw new Error(错误信息);
  }
  return 数据;
}

function 设置提示(文本, 是错误 = false) {
  const 提示 = document.getElementById("操作提示");
  提示.textContent = 文本;
  提示.classList.toggle("错误提示", 是错误);
}

// 请求后端生成当前选择状态的本地汇总报告并刷新预览区域。
async function 生成汇总报告() {
  const tab = document.getElementById("报告状态选择").value;
  const response = await fetch("/api/events/summary-report?tab=" + encodeURIComponent(tab));
  const payload = await response.json();
  if (!response.ok) {
    throw new Error(typeof payload.detail === "string" ? payload.detail : "生成报告失败");
  }
  当前汇总报告 = payload;
  渲染汇总报告(payload);
}

// 使用 DOM API 渲染报告概览和逐条事件，避免插入未转义 HTML。
function 渲染汇总报告(payload) {
  const 预览 = document.getElementById("汇总报告预览");
  const 错误提示 = document.getElementById("报告错误提示");
  const 风险概览 = document.getElementById("风险概览");
  const 事件明细 = document.getElementById("报告事件明细");
  document.getElementById("报告范围").textContent = "报告范围：" + payload["报告范围"];
  document.getElementById("报告生成时间").textContent = "生成时间：" + payload["生成时间"];
  风险概览.replaceChildren();
  Object.entries(payload["风险概览"]).forEach(([名称, 数量]) => {
    const 统计项 = document.createElement("div");
    const 标题 = document.createElement("dt");
    const 数值 = document.createElement("dd");
    标题.textContent = 名称;
    数值.textContent = String(数量);
    统计项.append(标题, 数值);
    风险概览.append(统计项);
  });
  事件明细.replaceChildren();
  payload["事件明细"].forEach((事件) => {
    const 卡片 = document.createElement("article");
    const 标题 = document.createElement("h4");
    const 信息 = document.createElement("dl");
    卡片.className = "报告事件卡片";
    标题.textContent = 事件["事件类型"] + "｜" + 事件["事件ID"];
    [["风险等级", 事件["风险等级"]], ["任务状态", 事件["任务状态"]], ["发生时间", 事件["发生时间"]], ["来源", 事件["来源"]], ["事件描述", 事件["事件描述"]], ["研判结论", 事件["研判结论"]], ["关键证据", (事件["关键证据"] || []).join("；")], ["建议处置", (事件["建议处置"] || []).join("；")], ["处置操作人", 事件["处置操作人"]], ["追加备注", (事件["追加备注"] || []).join("；")]].forEach(([名称, 内容]) => {
      const 标签 = document.createElement("dt");
      const 值 = document.createElement("dd");
      标签.textContent = 名称;
      值.textContent = 内容 || "暂无";
      信息.append(标签, 值);
    });
    卡片.append(标题, 信息);
    事件明细.append(卡片);
  });
  错误提示.hidden = true;
  错误提示.textContent = "";
  预览.hidden = false;
}

// 将报告生成时间转换为本地下载所需的紧凑时间戳。
function 构造报告文件名(payload) {
  const 时间 = String(payload["生成时间"] || "").replace(/[-:T+.]/g, "").replace(/Z$/, "").slice(0, 12);
  const 时间戳 = 时间.slice(0, 8) + "-" + 时间.slice(8, 12);
  return "异常事件汇总-" + payload["报告范围"] + "-" + 时间戳 + ".md";
}

// 将后端返回的 Markdown 字符串下载到本机浏览器，不写入服务器磁盘。
function 下载汇总Markdown() {
  if (!当前汇总报告) return;
  const blob = new Blob([当前汇总报告["Markdown"]], { type: "text/markdown;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = 构造报告文件名(当前汇总报告);
  link.click();
  URL.revokeObjectURL(url);
}

// 将报告接口错误或空状态显示为中文提示并隐藏旧预览。
function 显示报告错误(错误) {
  const 预览 = document.getElementById("汇总报告预览");
  const 错误提示 = document.getElementById("报告错误提示");
  当前汇总报告 = null;
  预览.hidden = true;
  错误提示.textContent = 错误.message === "该状态下暂无事件"
    ? "该状态下暂无事件"
    : "生成报告失败，请检查本地服务后重试";
  错误提示.hidden = false;
}

// 在打开事件时清除旧报告，使详情区域恢复为单一事件视图。
function 清除汇总报告预览() {
  const 预览 = document.getElementById("汇总报告预览");
  const 错误提示 = document.getElementById("报告错误提示");
  当前汇总报告 = null;
  预览.hidden = true;
  document.getElementById("风险概览").replaceChildren();
  document.getElementById("报告事件明细").replaceChildren();
  错误提示.textContent = "";
  错误提示.hidden = true;
}


// ---------- 启动 ----------
function 启动页面() {
  // 汇总报告预览与浏览器本地下载
  document.getElementById("生成汇总报告按钮").addEventListener("click", async () => {
    try {
      await 生成汇总报告();
    } catch (错误) {
      显示报告错误(错误);
    }
  });
  document.getElementById("下载Markdown按钮").addEventListener("click", 下载汇总Markdown);
  // 当前操作人与我负责筛选
  document.getElementById("当前操作人选择").addEventListener("change", async (事件) => {
    document.getElementById("临时昵称输入").hidden = 事件.target.value !== "临时昵称";
    if (当前任务 && 事件.target.value !== "临时昵称") await 读取并渲染任务(当前任务["任务ID"]);
    await 渲染事件列表();
  });
  document.getElementById("临时昵称输入").addEventListener("change", async () => {
    if (当前任务) await 读取并渲染任务(当前任务["任务ID"]);
    await 渲染事件列表();
  });
  document.getElementById("我负责筛选").addEventListener("change", () => 渲染事件列表());
  // 状态选择器
  document.getElementById("状态选择器").addEventListener("change", (e) => 切换标签(e.target.value));
  // JSON 模板
  document.getElementById("模板按钮").addEventListener("click", () => {
    document.getElementById("JSON模板区域").style.display = "block";
  });
  document.getElementById("关闭模板").addEventListener("click", () => {
    document.getElementById("JSON模板区域").style.display = "none";
  });
  document.getElementById("复制模板").addEventListener("click", () => {
    const 内容 = document.getElementById("JSON模板内容").textContent;
    navigator.clipboard.writeText(内容).then(() => {
      设置提示("JSON 模板已复制到剪贴板。");
    }).catch(() => {
      设置提示("复制失败，请手动复制。", true);
    });
  });
  // 模式切换
  document.getElementById("研判模式").addEventListener("change", () => {
    const 新模式 = document.getElementById("研判模式").value;
    document.getElementById("模式标识").textContent = "当前模式：" + 新模式;
    清空右侧详情();
    设置提示("所有操作只调用本地 JSON API，不会执行真实处置。");
  });
  // 上传
  document.getElementById("上传触发器").addEventListener("click", () => document.getElementById("JSON文件").click());
  document.getElementById("JSON文件").addEventListener("change", 读取上传文件);
  document.getElementById("清除事件按钮").addEventListener("click", () => 执行变更请求(清除事件历史).catch(错误 => 设置提示(错误.message, true)));
  // 审批
  document.getElementById("模拟处置按钮").addEventListener("click", () => 执行变更请求(() => 提交审批("批准模拟处置")));
  document.getElementById("人工复核按钮").addEventListener("click", () => 执行变更请求(() => 提交审批("人工复核")));
  document.getElementById("重新智能研判按钮").addEventListener("click", () => 执行变更请求(提交重新智能研判));
  // 协作操作
  document.getElementById("改派按钮").addEventListener("click", () => 执行变更请求(() => 提交改派()).catch(错误 => 设置提示(错误.message, true)));
  document.getElementById("备注按钮").addEventListener("click", () => 执行变更请求(() => 提交跟进备注()).catch(错误 => 设置提示(错误.message, true)));
  document.getElementById("修改为模拟处置按钮").addEventListener("click", () => 执行变更请求(() => 修改处置方式("批准模拟处置")).catch(错误 => 设置提示(错误.message, true)));
  document.getElementById("修改为人工复核按钮").addEventListener("click", () => 执行变更请求(() => 修改处置方式("人工复核")).catch(错误 => 设置提示(错误.message, true)));
  // 初始化：渲染待处理列表
  渲染事件列表();
  清空右侧详情();
  setInterval(自动刷新事件列表, 5000);
}

启动页面();
