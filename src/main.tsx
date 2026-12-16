import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import "./styles.css";
type Product = {
  title: string;
  price?: string;
  image_url?: string;
  product_url: string;
  product_id?: string;
  sales?: string;
  rating?: string;
  shop?: string;
  shipping?: string;
  attributes?: string[];
  captured_at: string;
  description?: string;
  ozon_status?: "待编辑" | "待上架" | "已提交";
};
const CLOUD_URL_KEY = "pdd-cloud-url";
const tabs = ["采集工作台", "采集结果", "商品池", "云端同步", "使用说明"];
type CollectorEvent =
  | { event: "ready" | "started" }
  | { event: "browser_ready" | "warning" | "error" | "exited"; message: string }
  | { event: "page_started"; page: number; keyword?: string }
  | { event: "product_collected"; product: Product; current: number; total: number; title: string }
  | { event: "completed"; count: number; reason: string }
  | { event: "cloud_error"; message: string }
  | { event: "cloud_uploaded"; count: number; changed: number }
  | { event: "cloud_downloaded"; items: Product[]; total: number };
function loadProducts(): Product[] {
  try {
    const rows = JSON.parse(localStorage.getItem("pdd-products-v1") ?? "[]");
    return Array.isArray(rows) ? rows : [];
  } catch {
    return [];
  }
}
function App() {
  const [tab, T] = useState("采集工作台"),
    [keyword, K] = useState(""),
    [link, L] = useState(""),
    [pages, P] = useState(1),
    [delay, D] = useState(4),
    [limit, M] = useState(50),
    [phase, Q] = useState("idle"),
    [status, S] = useState("就绪：仅读取商品页面可见信息"),
    [products, A] = useState<Product[]>(loadProducts),
    [error, E] = useState("");
  const [cloudUrl, setCloudUrl] = useState(() => {
    const saved = localStorage.getItem(CLOUD_URL_KEY);
    return !saved || ["https://211.101.247.7", "http://127.0.0.1:8787"].includes(saved)
      ? "https://xuanpin.wasapi.cn" : saved;
  });
  const [cloudToken, setCloudToken] = useState("");
  const [cloudBusy, setCloudBusy] = useState(false);
  const [cloudStatus, setCloudStatus] = useState("");
  const [pool, setPool] = useState<Product[]>(() => { try { const v = JSON.parse(localStorage.getItem("pdd-product-pool-v1") || "[]"); return Array.isArray(v) ? v : []; } catch { return []; } });
  const [editing, setEditing] = useState<Product | null>(null);
  const busy = cloudBusy || ["running", "opening", "stopping"].includes(phase);
  useEffect(() => {
    try {
      localStorage.setItem("pdd-products-v1", JSON.stringify(products));
    } catch {
      E("无法保存商品库，请及时导出 CSV");
    }
  }, [products]);
  useEffect(() => { localStorage.setItem("pdd-product-pool-v1", JSON.stringify(pool)); }, [pool]);
  const addToPool = () => setPool(old => { const m = new Map(old.map(p => [p.product_id, p])); products.forEach(p => m.set(p.product_id, { ...p, ...m.get(p.product_id), ozon_status: m.get(p.product_id)?.ozon_status || "待编辑" })); return [...m.values()]; });
  useEffect(() => {
    const p = listen<CollectorEvent>(
      "collector-event",
      ({ payload: e }) => {
        const ev = e.event;
        if (ev === "cloud_error") {
          setCloudBusy(false);
          setCloudStatus(e.message);
        } else if (ev === "cloud_uploaded") {
          setCloudBusy(false);
          setCloudStatus(`已提交 ${e.count} 件，云端新增或更新 ${e.changed} 件`);
        } else if (ev === "cloud_downloaded") {
          setCloudBusy(false);
          A(old => {
            const merged = new Map(old.map(item => [item.product_id, item]));
            for (const item of e.items) {
              const existing = merged.get(item.product_id);
              if (!existing || Date.parse(item.captured_at) > Date.parse(existing.captured_at)) {
                merged.set(item.product_id, item);
              }
            }
            return [...merged.values()];
          });
          setCloudStatus(`已拉取最近 ${e.items.length} 件；云端共 ${e.total} 件`);
        } else if (ev === "browser_ready") {
          Q("ready");
          S(e.message);
        } else if (ev === "ready") {
        } else if (ev === "started") {
          Q((phase) => (phase === "stopping" ? phase : "running"));
          S((message) => message === "正在停止采集" ? message : "采集任务已启动");
        } else if (ev === "product_collected") {
          const item = e.product;
          A((old) => [
            ...old.filter((x) => x.product_id !== item.product_id),
            item,
          ]);
          S(`已读取 ${e.current}/${e.total}：${e.title}`);
        } else if (ev === "page_started") S(`正在读取${e.keyword ? `「${e.keyword}」搜索结果` : "当前商品列表"}第 ${e.page} 页`);
        else if (ev === "warning") S(e.message);
        else if (ev === "completed") {
          Q("ready");
          S(
            (
              {
                stopped: `已停止，本轮取得 ${e.count} 件`,
                login: "请在 Edge 完成登录后重新开始",
                verification: "遇到验证，任务已停止；请在 Edge 处理后重新开始",
                no_links: "列表未发现可读商品链接；请确认列表已加载，或打开详情后读取当前页",
                not_listing: "当前是商品详情页。请先在 Edge 打开品类列表，或点「读取当前页」",
                unexpected: "页面跳转或商品 ID 不一致，任务已停止",
                unavailable: "商品不可用",
                not_product: "请先在采集窗口打开一个商品详情页",
                empty:
                  "商品页尚未显示可识别的标题；加载完成后可点「读取当前页」",
              } as Record<string, string>
            )[e.reason] ?? `采集完成：本轮取得 ${e.count} 件`,
          );
        } else if (ev === "error") {
          Q((phase) => (phase === "opening" ? "idle" : "ready"));
          E(e.message);
          S("采集遇到问题");
        } else if (ev === "exited") {
          setCloudBusy(false);
          Q("idle");
          S(e.message);
        }
      },
    );
    void p.catch(() => E("请在 Tauri 桌面应用中运行，网页预览不支持采集。"));
    return () => {
      void p.then((f) => f()).catch(() => {});
    };
  }, []);
  const start = async (mode: "input" | "detail" | "list" = "input") => {
    const currentPage = mode === "detail";
    E("");
    if (
      !currentPage &&
      (!Number.isInteger(pages) ||
        pages < 1 ||
        pages > 10 ||
        !Number.isInteger(limit) ||
        limit < 1 ||
        limit > 100 ||
        delay < 2 ||
        delay > 30)
    ) {
      E("请检查搜索页数、页面间隔和商品数");
      return;
    }
    Q("running");
    try {
      await invoke("start_collector", {
        keyword: mode === "input" ? keyword.trim() : "",
        productUrl: mode === "input" ? link.trim() || null : null,
        pages: currentPage ? 1 : pages,
        delay: currentPage ? 4 : delay,
        maxItems: currentPage ? 1 : limit,
        currentPage,
        currentList: mode === "list",
      });
    } catch (e) {
      Q("ready");
      E(String(e));
    }
  };
  const login = async () => {
    E("");
    Q("opening");
    try {
      await invoke("start_login");
    } catch (e) {
      Q("idle");
      E(String(e));
    }
  };
  const syncCloud = async (operation: "upload" | "download") => {
    setCloudBusy(true);
    setCloudStatus(operation === "upload" ? "正在上传…" : "正在拉取…");
    try {
      localStorage.setItem(CLOUD_URL_KEY, cloudUrl.trim());
      await invoke("sync_cloud", {
        operation, base: cloudUrl.trim(), token: cloudToken.trim(),
        items: operation === "upload" ? products : [],
      });
    } catch (e) {
      setCloudBusy(false);
      setCloudStatus(String(e));
    }
  };
  const exportCsv = () => {
    const q = (v: unknown) => {
      let text = String(v ?? "");
      if (/^[\s\uFEFF]*[=+@-]|^[\t\r\n]/.test(text)) text = "'" + text;
      return '"' + text.replace(/"/g, '""') + '"';
    };
    const rows = [
      [
        "商品标题",
        "价格",
        "销量提示",
        "评价提示",
        "店铺",
        "物流提示",
        "商品ID",
        "商品链接",
        "主图",
        "采集时间",
        "商品属性",
      ],
      ...products.map((p) => [
        p.title,
        p.price,
        p.sales,
        p.rating,
        p.shop,
        p.shipping,
        p.product_id,
        p.product_url,
        p.image_url,
        p.captured_at,
        p.attributes?.join("；"),
      ]),
    ];
    const blob = new Blob(
      ["\ufeff" + rows.map((r) => r.map(q).join(",")).join("\r\n")],
      { type: "text/csv;charset=utf-8" },
    );
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "拼多多正向商品信息.csv";
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  };
  return (
    <div className="app">
      <aside>
        <div className="logo">
          PDD <span>INSIGHT</span>
        </div>
        <div className="aside-caption">正向商品信息采集</div>
        {tabs.map((x) => (
          <button
            className={tab === x ? "nav active" : "nav"}
            onClick={() => T(x)}
            key={x}
          >
            <i>{x === "采集工作台" ? "⌕" : x === "采集结果" ? "▦" : x === "商品池" ? "✦" : x === "云端同步" ? "⇅" : "ⓘ"}</i>
            {x}
          </button>
        ))}
        <div className="aside-bottom">
          <b>本地运行</b>
          <small>由 Edge 提供浏览会话</small>
        </div>
      </aside>
      <main>
        <header>
          <div>
            <div className="eyebrow">PINDUODUO · PRODUCT RESEARCH</div>
            <h1>{tab}</h1>
          </div>
          <div className="header-status" role="status">
            <span className={busy ? "pulse" : ""} />
            {status}
          </div>
        </header>
        {error && (
          <div className="error" role="alert">
            {error}
          </div>
        )}
        {tab === "采集工作台" && (
          <>
            <section className="hero">
              <div>
                <div className="eyebrow">PRODUCT INTELLIGENCE</div>
                <h2>
                  把商品页信息，<em>整理成可用数据。</em>
                </h2>
                <p>
                  输入关键词或商品链接，使用已登录的 Edge
                  浏览页面，并将公开展示的商品信息整理到本地。
                </p>
              </div>
              <div className="hero-mark">
                P<span>DD</span>
              </div>
            </section>
            <div className="layout">
              <section className="panel form-panel">
                <div className="panel-heading">
                  <div>
                    <b>创建采集任务</b>
                    <small>正向采集 · 页面可见信息</small>
                  </div>
                  <span className="tag">本地保存</span>
                </div>
                <label className="field-title" htmlFor="keyword">
                商品品类 / 关键词
                </label>
                <textarea
                  id="keyword"
                  rows={2}
                  maxLength={1700}
                  disabled={busy}
                  value={keyword}
                  onChange={(e) => K(e.target.value)}
                  placeholder="例如：厨房收纳，露营灯，宠物用品（逗号或换行分隔）"
                />
                <div className="or">
                  <span>或直接输入商品链接</span>
                </div>
                <label className="field-title" htmlFor="product-url">
                  拼多多批发商品详情页
                </label>
                <input
                  id="product-url"
                  disabled={busy}
                  value={link}
                  onChange={(e) => L(e.target.value)}
                  placeholder="https://pifa.pinduoduo.com/goods/detail/?gid=..."
                />
                <div className="settings">
                  <label>
                    每个列表最多页数
                    <input
                      type="number"
                      min={1}
                      max={10}
                      value={pages}
                      onChange={(e) => P(+e.target.value)}
                    />
                  </label>
                  <label>
                    页面间隔（秒）
                    <input
                      type="number"
                      min={2}
                      max={30}
                      value={delay}
                      onChange={(e) => D(+e.target.value)}
                    />
                  </label>
                  <label>
                    最多商品数
                    <input
                      type="number"
                      min={1}
                      max={100}
                      value={limit}
                      onChange={(e) => M(+e.target.value)}
                    />
                  </label>
                </div>
                <div className="actions">
                  <button
                    className="primary"
                    disabled={
                      busy || phase !== "ready" || (!keyword.trim() && !link.trim())
                    }
                    onClick={() => void start()}
                  >
                    开始采集 <span>→</span>
                  </button>
                  <button
                    className="secondary"
                    disabled={busy}
                    onClick={() => void login()}
                  >
                    打开 Edge 并登录
                  </button>
                  <button
                    className="secondary"
                    disabled={cloudBusy || phase !== "ready"}
                    onClick={() => void start("detail")}
                  >
                    读取当前页
                  </button>
                  <button
                    className="secondary"
                    disabled={busy || phase !== "ready"}
                    onClick={() => void start("list")}
                  >
                    采集当前品类列表
                  </button>
                  <button
                    className="stop"
                    disabled={phase !== "running"}
                    onClick={() => {
                      Q("stopping");
                      S("正在停止采集");
                      void invoke("stop_collector").catch((e) => {
                        Q("running");
                        E(String(e));
                      });
                    }}
                  >
                    停止
                  </button>
                </div>
                <small className="hint">
                  仅采集拼多多批发站。可输入多个品类名称，在批发站搜索后逐件读取；也可在采集窗口打开批发站列表页后点「采集当前品类列表」。商品详情链接优先于搜索词。
                </small>
              </section>
              <section className="panel info-panel">
                <div className="panel-heading">
                  <div>
                    <b>可采集字段</b>
                    <small>以页面实际呈现为准</small>
                  </div>
                </div>
                <div className="field-list">
                  {[
                    ["01", "商品标题", "名称、页面标题"],
                    ["02", "价格信息", "当前展示价格"],
                    ["03", "销量与评价", "已拼/已售、评价提示"],
                    ["04", "店铺与物流", "店铺名、发货/包邮提示"],
                    ["05", "商品图片", "页面主图链接"],
                    ["06", "商品属性", "页面内可识别规格文本"],
                  ].map((x) => (
                    <div className="field-row" key={x[0]}>
                      <span>{x[0]}</span>
                      <div>
                        <b>{x[1]}</b>
                        <small>{x[2]}</small>
                      </div>
                      <i>↗</i>
                    </div>
                  ))}
                </div>
                <div className="note">
                  <b>采集原则</b>
                  <p>
                    只整理普通用户页面可见的商品信息。需要登录、验证或页面结构无法识别时，请在
                    Edge 中人工处理；不绕过验证、不调用未公开接口。
                  </p>
                </div>
              </section>
            </div>
            <Results products={products} exportCsv={exportCsv} />
          </>
        )}
        {tab === "采集结果" && (
          <Results products={products} exportCsv={exportCsv} addToPool={addToPool} />
        )}
        {tab === "商品池" && <ProductPool pool={pool} onEdit={setEditing} onRemove={id => setPool(old => old.filter(p => p.product_id !== id))} />}
        {tab === "云端同步" && (
          <section className="panel form-panel">
            <div className="panel-heading"><div><b>同步商品库</b><small>云端 API：xuanpin.wasapi.cn</small></div></div>
            <label className="field-title" htmlFor="cloud-url">API 地址</label>
            <input id="cloud-url" value={cloudUrl} onChange={e => setCloudUrl(e.target.value)} disabled={busy} />
            <label className="field-title" htmlFor="cloud-token">API 令牌（仅当前会话）</label>
            <input id="cloud-token" type="password" autoComplete="off" value={cloudToken} onChange={e => setCloudToken(e.target.value)} disabled={busy} />
            <div className="actions">
              <button className="primary" disabled={busy || !cloudToken.trim() || !cloudUrl.trim() || !products.length} onClick={() => void syncCloud("upload")}>上传本地商品</button>
              <button className="secondary" disabled={busy || !cloudToken.trim() || !cloudUrl.trim()} onClick={() => void syncCloud("download")}>拉取最近商品</button>
            </div>
            <p role="status">{cloudStatus}</p>
            <small className="hint">通过 HTTPS 连接选品服务。</small>
          </section>
        )}
        {tab === "使用说明" && (
          <section className="panel help">
            <h2>使用流程</h2>
            <ol>
              <li>打开 Edge 并登录拼多多批发站。</li>
              <li>
                在应用打开的 Edge
                中进入 pifa.pinduoduo.com 商品详情页，点击「读取当前页」；也可粘贴详情链接或输入关键词。
              </li>
              <li>搜索模式通过批发站的搜索框提交关键词，从结果页寻找可见商品链接，再依次读取详情。</li>
              <li>也可在同一个 Edge 标签页内打开品类列表，再点「采集当前品类列表」。</li>
              <li>在结果区查看记录并导出 CSV。</li>
            </ol>
            <p>
              结果按商品 ID
              保存在本机，可导出备份。搜索结果页的页面结构可能调整；如无法识别链接，请复制单个商品详情链接采集。
            </p>
          </section>
        )}
      </main>
      {editing && <EditProduct item={editing} onChange={setEditing} onSave={p => { setPool(old => old.map(x => x.product_id === p.product_id ? p : x)); setEditing(null); }} onClose={() => setEditing(null)} onImage={file => { const reader = new FileReader(); reader.onload = () => setEditing(old => old ? { ...old, image_url: String(reader.result) } : old); reader.readAsDataURL(file); }} />}
    </div>
  );
}
function Results({
  products,
  exportCsv,
  addToPool,
}: {
  products: Product[];
  exportCsv: () => void;
  addToPool?: () => void;
}) {
  const [copyStatus, setCopyStatus] = useState<{ url: string; text: string }>();
  return (
    <section className="panel results">
      <div className="panel-heading">
        <div>
          <b>本地商品库</b>
          <small>已收集 {products.length} 件商品</small>
        </div>
        <button
          className="secondary"
          disabled={!products.length}
          onClick={exportCsv}
        >
          导出 CSV ↓
        </button>
        {addToPool && <button className="primary" disabled={!products.length} onClick={addToPool}>全部加入商品池 →</button>}
      </div>
      {!products.length ? (
        <div className="empty">
          <span>▤</span>
          <b>等待采集结果</b>
          <small>采集到的商品信息会显示在这里</small>
        </div>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>商品</th>
                <th>当前价格</th>
                <th>销量 / 评价</th>
                <th>店铺 / 物流</th>
                <th>采集时间</th>
              </tr>
            </thead>
            <tbody>
              {products.map((p, i) => (
                <tr key={p.product_url + i}>
                  <td>
                    <div className="prod">
                      <div className="thumb">
                        {p.image_url && (
                          <img
                            alt=""
                            loading="lazy"
                            src={p.image_url}
                            referrerPolicy="no-referrer"
                          />
                        )}
                      </div>
                      <div>
                        <b>{p.title}</b>
                        <small>商品 ID：{p.product_id}</small>
                        <button
                          className="copy-link"
                          onClick={async () => {
                            let text = "已复制";
                            try { await navigator.clipboard.writeText(p.product_url); }
                            catch { text = "复制失败，可从 CSV 读取"; }
                            setCopyStatus({ url: p.product_url, text });
                          }}
                        >
                          {copyStatus?.url === p.product_url ? copyStatus.text : "复制商品链接"}
                        </button>
                        {!!p.attributes?.length && (
                          <details>
                            <summary>商品属性</summary>
                            {p.attributes.map((a) => (
                              <p key={a}>{a}</p>
                            ))}
                          </details>
                        )}
                      </div>
                    </div>
                  </td>
                  <td className="price">{p.price || "—"}</td>
                  <td>
                    {p.sales || "—"}
                    <small>{p.rating || ""}</small>
                  </td>
                  <td>
                    {p.shop || "—"}
                    <small>{p.shipping || ""}</small>
                  </td>
                  <td>{new Date(p.captured_at).toLocaleString()}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

function ProductPool({ pool, onEdit, onRemove }: { pool: Product[]; onEdit: (p: Product) => void; onRemove: (id?: string) => void }) {
  return <section className="panel results"><div className="panel-heading"><div><b>Ozon 商品池</b><small>{pool.length} 件商品 · 编辑完成后准备上架</small></div><span className="tag">本地草稿</span></div>{!pool.length ? <div className="empty"><span>✦</span><b>商品池还是空的</b><small>从采集结果加入商品开始整理</small></div> : <div className="pool-grid">{pool.map(p => <article className="pool-card" key={p.product_id}><div className="pool-image">{p.image_url && <img src={p.image_url} alt="" />}</div><div className="pool-body"><span className="status-pill">{p.ozon_status || "待编辑"}</span><h3>{p.title}</h3><p>{p.description || "尚未填写 Ozon 商品详情"}</p><div className="pool-meta">{p.price || "未定价"} · ID {p.product_id}</div><div className="pool-actions"><button className="secondary" onClick={() => onEdit(p)}>编辑商品</button><button className="copy-link" onClick={() => onRemove(p.product_id)}>移出商品池</button></div></div></article>)}</div>}</section>;
}

function EditProduct({ item, onChange, onSave, onClose, onImage }: { item: Product; onChange: (p: Product) => void; onSave: (p: Product) => void; onClose: () => void; onImage: (f: File) => void }) {
  const set = (key: keyof Product, value: string) => onChange({ ...item, [key]: value });
  return <div className="modal-backdrop"><section className="edit-modal"><div className="panel-heading"><div><b>编辑 Ozon 商品</b><small>商品池草稿</small></div><button className="copy-link" onClick={onClose}>关闭 ×</button></div><div className="edit-layout"><div><div className="edit-preview">{item.image_url && <img src={item.image_url} alt="商品主图" />}</div><label className="secondary upload-btn">上传/替换图片<input type="file" accept="image/*" onChange={e => e.target.files?.[0] && onImage(e.target.files[0])} /></label><label className="field-title">AI 改图指令</label><input disabled value="清爽白底，突出商品主体，适合 Ozon 主图" /><small className="hint">当前版本支持上传处理后的图片；AI 图像生成服务接入后可按指令生成。</small></div><div><label className="field-title">Ozon 商品标题</label><input value={item.title} onChange={e => set("title", e.target.value)} /><label className="field-title">售价（RUB）</label><input value={item.price || ""} onChange={e => set("price", e.target.value)} placeholder="例如 1290" /><label className="field-title">商品详情</label><textarea rows={7} value={item.description || ""} onChange={e => set("description", e.target.value)} placeholder="描述材质、尺寸、使用场景和包装内容" /><label className="field-title">准备状态</label><select value={item.ozon_status || "待编辑"} onChange={e => onChange({ ...item, ozon_status: e.target.value as Product["ozon_status"] })}><option>待编辑</option><option>待上架</option><option>已提交</option></select></div></div><div className="actions"><button className="primary" onClick={() => onSave({ ...item, ozon_status: item.ozon_status === "待编辑" ? "待上架" : item.ozon_status })}>保存商品</button><button className="secondary" onClick={onClose}>取消</button></div></section></div>;
}
createRoot(document.getElementById("root")!).render(<App />);
