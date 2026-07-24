// 监听状态页只读取本地 API，并将原始日志作为纯文本渲染。
let 当前偏移量 = 0;
const 每页数量 = 50;

function 创建文本节点(tagName, text) {
  // 创建只含文本内容的 DOM 节点，避免把原始日志解析为页面标记。
  const element = document.createElement(tagName);
  element.textContent = text ?? "无";
  return element;
}

function 渲染监听概览(状态) {
  // 将监听摘要字段渲染为固定数量的统计卡片。
  const 容器 = document.getElementById("监听状态");
  容器.replaceChildren();
  const 字段 = ["最近心跳", "原始日志数", "解析成功数", "解析失败数", "最近错误"];
  字段.forEach((名称) => {
    const 卡片 = document.createElement("article");
    卡片.className = "监听统计卡片";
    卡片.append(创建文本节点("small", 名称), 创建文本节点("strong", 状态[名称]));
    容器.append(卡片);
  });
}

function 渲染日志源(日志源) {
  // 展示每个已读取文件的持久化游标，而不访问文件系统。
  const 容器 = document.getElementById("日志源列表");
  容器.replaceChildren();
  if (日志源.length === 0) {
    容器.append(创建文本节点("p", "监听器尚未读取任何本地日志文件。"));
    return;
  }
  日志源.forEach((来源) => {
    const 卡片 = document.createElement("article");
    卡片.className = "日志源卡片";
    卡片.append(
      创建文本节点("strong", 来源["日志源"]),
      创建文本节点("small", "路径：" + 来源["文件路径"]),
      创建文本节点("small", "读取位置：" + 来源["读取位置"]),
      创建文本节点("small", "更新时间：" + 来源["更新时间"]),
    );
    容器.append(卡片);
  });
}

function 添加字段(列表, 名称, 值) {
  // 向详情定义列表安全追加一组字段名称和文本值。
  列表.append(创建文本节点("dt", 名称), 创建文本节点("dd", 值));
}

function 渲染原始日志(日志列表, 追加) {
  // 使用文本节点展示原始内容、解析状态和本地关联信息。
  const 容器 = document.getElementById("原始日志列表");
  if (!追加) 容器.replaceChildren();
  日志列表.forEach((日志) => {
    const 卡片 = document.createElement("article");
    卡片.className = "原始日志卡片";
    const 原始内容 = 创建文本节点("pre", 日志["原始内容"]);
    const 字段 = document.createElement("dl");
    添加字段(字段, "日志源", 日志["日志源"]);
    添加字段(字段, "解析状态", 日志["解析状态"]);
    添加字段(字段, "重试次数", 日志["重试次数"]);
    添加字段(字段, "关联任务", 日志["关联任务ID"]);
    添加字段(字段, "错误摘要", 日志["错误摘要"]);
    添加字段(字段, "结构化字段", 日志["结构化字段"] ? JSON.stringify(日志["结构化字段"]) : "无");
    卡片.append(创建文本节点("strong", "原始日志 #" + 日志["原始日志ID"]), 原始内容, 字段);
    容器.append(卡片);
  });
  if (!追加 && 日志列表.length === 0) 容器.append(创建文本节点("p", "尚无已保存的本地原始日志。"));
}

async function 刷新监听数据() {
  // 同时读取当前监听摘要和第一页原始日志，并显示本地错误摘要。
  try {
    const [状态响应, 日志响应] = await Promise.all([
      fetch("/api/monitoring/status"),
      fetch("/api/monitoring/raw-logs?offset=0&limit=" + 每页数量),
    ]);
    if (!状态响应.ok || !日志响应.ok) throw new Error("本地服务暂不可用");
    const 状态数据 = await 状态响应.json();
    const 日志数据 = await 日志响应.json();
    当前偏移量 = 日志数据["原始日志"].length;
    渲染监听概览(状态数据["监听状态"]);
    渲染日志源(状态数据["日志源"]);
    渲染原始日志(日志数据["原始日志"], false);
    document.getElementById("日志分页信息").textContent = "已显示 " + 当前偏移量 + " / " + 日志数据["分页"]["总数"] + " 条";
    document.getElementById("监听提示").textContent = "页面每 5 秒自动刷新；只展示本地模拟日志。";
  } catch (_error) {
    document.getElementById("监听提示").textContent = "无法读取本地监听状态，请确认 Web 服务正在运行。";
  }
}

async function 加载更多日志() {
  // 请求下一页本地持久化日志并追加到当前列表末尾。
  const 响应 = await fetch("/api/monitoring/raw-logs?offset=" + 当前偏移量 + "&limit=" + 每页数量);
  if (!响应.ok) return;
  const 数据 = await 响应.json();
  渲染原始日志(数据["原始日志"], true);
  当前偏移量 += 数据["原始日志"].length;
  document.getElementById("日志分页信息").textContent = "已显示 " + 当前偏移量 + " / " + 数据["分页"]["总数"] + " 条";
}

async function 清除监听历史() {
  // 清除已保存监听历史，并保留已创建的安全事件任务。
  if (!window.confirm("将清除监听页的原始日志和解析历史，不会删除已创建事件，是否继续？")) return;
  const 响应 = await fetch("/api/monitoring/history", { method: "DELETE" });
  if (!响应.ok) throw new Error("清除监听历史失败");
  当前偏移量 = 0;
  await 刷新监听数据();
  document.getElementById("监听提示").textContent = "监听历史已清除，后续新增日志仍会继续监听。";
}

function 启动监听页面() {
  // 初始化页面并固定每五秒刷新一次摘要和首页日志。
  document.getElementById("加载更多日志").addEventListener("click", () => 加载更多日志());
  document.getElementById("清除监听事件按钮").addEventListener("click", () => 清除监听历史().catch(() => {
    document.getElementById("监听提示").textContent = "清除监听历史失败，请确认本地服务正在运行。";
  }));
  刷新监听数据();
  setInterval(刷新监听数据, 5000);
}

启动监听页面();
