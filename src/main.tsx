import { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import "./styles.css";
type OzonAttribute = { id: number; complex_id?: number; values: Array<{ value?: string; dictionary_value_id?: number }> };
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
  ozon_status?: "待编辑" | "待上架" | "导入中" | "已创建" | "已提交" | "已入库" | "已归档" | "导入失败";
  description_category_id?: number;
  type_id?: number;
  ozon_attributes?: OzonAttribute[];
  vat?: string;
  depth?: number; width?: number; height?: number; weight?: number;
  dimension_unit?: string; weight_unit?: string; currency_code?: string;
  barcode?: string; offer_id?: string;
  images?: string[]; old_price?: string;
  ozon_product_id?: number; ozon_task_id?: number; ozon_import_status?: string; ozon_store_id?: string;
  updated_at?: string;
  deleted_at?: string;
};
const CLOUD_URL_KEY = "pdd-cloud-url";
const CLOUD_AUTO_KEY = "pdd-cloud-auto";
const CLOUD_INTERVAL_KEY = "pdd-cloud-auto-minutes";
const CLOUD_LAST_SYNC_KEY = "pdd-cloud-last-sync";
const CLOUD_QUEUE_KEY = "pdd-cloud-upload-queue-v1";
const CLOUD_LAST_UPLOAD_KEY = "pdd-cloud-last-upload";
const OZON_STORES_KEY = "pdd-ozon-stores-v1";
type PoolCloudRecord = { product_id: string; updated_at: string; deleted: boolean; payload: Product };
type WorkLog = { id: string; at: string; action: string; detail: string };
const LOG_KEY = "pdd-work-log-v1";
function loadLogs(): WorkLog[] { try { return JSON.parse(localStorage.getItem(LOG_KEY) || "[]"); } catch { return []; } }
type OzonStore = { id: string; name: string; clientId: string };
type OzonWarehouse = { warehouse_id: number; name: string; status: string; is_rfbs: boolean };
type OzonChat = { chat_id: string; status: string; type: string; unread_count: number; messages: Array<{message_id:string;created_at:string;data:string[];is_read:boolean;is_image:boolean;user:{id:string;type:string}}> };
type CollectionCheckpoint = { run_id: string; keyword: string; next_page: number; total_received: number; reason: string };
function createStoreId(): string {
  try {
    if (globalThis.crypto?.randomUUID) return `store_${globalThis.crypto.randomUUID()}`;
  } catch {
    // Fall back for WebView versions that expose crypto without randomUUID.
  }
  const bytes = new Uint8Array(16);
  try {
    globalThis.crypto?.getRandomValues?.(bytes);
  } catch {
    for (let index = 0; index < bytes.length; index += 1) bytes[index] = Math.floor(Math.random() * 256);
  }
  return `store_${Date.now().toString(36)}_${Array.from(bytes, (value) => value.toString(16).padStart(2, "0")).join("")}`;
}
const tabs = ["采集工作台", "采集结果", "商品池", "Ozon店铺管理", "Ozon上架", "Ozon下架", "选品规则", "工作日志", "使用说明"];
type SelectionRule = { id: string; name: string; keywords: string; action: "include" | "exclude"; enabled: boolean };
const RULES_KEY = "pdd-selection-rules-v1";
function loadRules(): SelectionRule[] { try { return JSON.parse(localStorage.getItem(RULES_KEY) || "[]"); } catch { return []; } }
type CollectorEvent =
  | { event: "ready" | "started" }
  | { event: "browser_ready" | "warning" | "error" | "exited"; message: string }
  | { event: "checkpoint_available"; run_id: string; keyword?: string; next_page: number; total_received: number; reason: string }
  | { event: "page_started"; page: number; keyword?: string }
  | { event: "product_collected"; product: Product; current: number; total: number; title: string }
  | { event: "completed"; count: number; reason: string; resumable?: boolean; next_page?: number; keyword?: string; total_received?: number }
  | { event: "cloud_error"; message: string; operation?: string; batch_id?: string | null }
  | { event: "ozon_error"; store_id: string; message: string; background?: boolean }
  | { event: "cloud_uploaded"; count: number; changed: number; batch_id?: string | null }
  | { event: "cloud_downloaded"; items: Product[]; total: number }
  | { event: "cloud_synced"; products: Product[]; pool: PoolCloudRecord[]; settings: { updated_at: string; selection_rules: SelectionRule[]; work_logs: WorkLog[] }; product_total: number; pool_total: number; product_changed: number; pool_changed: number; synced_at: string }
  | { event: "ozon_submitted"; count: number; task_id: number; store_id: string; offer_ids: string[] }
  | { event: "ozon_task_status"; task_id: string; store_id: string; result: { items?: Array<{offer_id:string;product_id?:number;status:string;errors?:Array<{message?:string;attribute_id?:number}>}> } }
  | { event: "ozon_validated"; store_id: string; valid: boolean }
  | { event: "ozon_warehouses"; store_id: string; warehouses: OzonWarehouse[] }
  | { event: "ozon_archive_result"; store_id: string; product_ids: number[]; archived: boolean; success: boolean }
  | { event: "ozon_stock_result"; store_id: string; items: Array<{product_id:number;updated:boolean;errors?:Array<{code?:string;message?:string}>}>; stock: number }
  | { event: "ozon_messages"; store_id: string; chats: OzonChat[]; unread: number; background?: boolean };
function loadProducts(): Product[] {
  try {
    const rows = JSON.parse(localStorage.getItem("pdd-products-v1") ?? "[]");
    return Array.isArray(rows) ? rows : [];
  } catch {
    return [];
  }
}
function loadPool(): Product[] {
  try {
    const rows = JSON.parse(localStorage.getItem("pdd-product-pool-v1") || "[]");
    return Array.isArray(rows) ? rows.map((p: Product) => ({
      ...p,
      updated_at: p.updated_at || p.captured_at || new Date(0).toISOString(),
    })) : [];
  } catch {
    return [];
  }
}
function loadUploadQueue(): Product[] {
  try {
    const rows = JSON.parse(localStorage.getItem(CLOUD_QUEUE_KEY) || "[]");
    return Array.isArray(rows) ? rows.filter((p: Product) => p?.product_id && p?.captured_at) : [];
  } catch {
    return [];
  }
}
function persistUploadQueue(rows: Product[]) {
  try {
    localStorage.setItem(CLOUD_QUEUE_KEY, JSON.stringify(rows));
  } catch {
    // Products remain in the in-memory queue and will be retried during this session.
  }
}
function loadStores(): OzonStore[] {
  try {
    const rows = JSON.parse(localStorage.getItem(OZON_STORES_KEY) || "[]");
    return Array.isArray(rows) ? rows.filter((row) => row?.id && row?.clientId) : [];
  } catch {
    return [];
  }
}
function touch(p: Product, deleted = false): Product {
  const at = new Date().toISOString();
  return { ...p, updated_at: at, deleted_at: deleted ? at : undefined };
}
function mergeCloudProducts(local: Product[], remote: Product[]): Product[] {
  const merged = new Map(local.map((item) => [item.product_id, item]));
  for (const item of remote) {
    const existing = merged.get(item.product_id);
    if (!existing || Date.parse(item.captured_at) > Date.parse(existing.captured_at)) {
      merged.set(item.product_id, item);
    }
  }
  return [...merged.values()];
}
function mergeCloudPool(local: Product[], remote: PoolCloudRecord[]): Product[] {
  const merged = new Map(local.map((item) => [item.product_id, item]));
  for (const record of remote) {
    const existing = merged.get(record.product_id);
    if (existing && Date.parse(existing.updated_at || "") >= Date.parse(record.updated_at)) continue;
    merged.set(record.product_id, record.deleted
      ? { product_id: record.product_id, title: "", product_url: "", captured_at: "", updated_at: record.updated_at, deleted_at: record.updated_at }
      : { ...record.payload, product_id: record.product_id, updated_at: record.updated_at, deleted_at: undefined });
  }
  return [...merged.values()];
}
function App() {
  const [tab, T] = useState("采集工作台"),
    [keyword, K] = useState(""),
    [link, L] = useState(""),
    [pages, P] = useState(1),
    [delay, D] = useState(4),
    [limit, M] = useState(50),
    [phase, Q] = useState("idle"),
    [checkpoint, setCheckpoint] = useState<CollectionCheckpoint | null>(null),
    [status, S] = useState("就绪：仅读取商品页面可见信息"),
    [products, A] = useState<Product[]>(loadProducts),
    [error, E] = useState("");
  const [rules, setRules] = useState<SelectionRule[]>(loadRules);
  const [logs, setLogs] = useState<WorkLog[]>(loadLogs);
  const [settingsUpdatedAt, setSettingsUpdatedAt] = useState(() => localStorage.getItem("pdd-settings-updated-at") || "1970-01-01T00:00:00.000Z");
  const [ruleDraft, setRuleDraft] = useState<SelectionRule>({id:"",name:"",keywords:"",action:"include",enabled:true});
  useEffect(() => {
    localStorage.setItem(RULES_KEY, JSON.stringify(rules));
  }, [rules]);
  useEffect(() => {
    localStorage.setItem(LOG_KEY, JSON.stringify(logs.slice(0,500)));
  }, [logs]);
  const markSettingsChanged = () => { const stamp = new Date(Date.now() + 5).toISOString(); setSettingsUpdatedAt(stamp); localStorage.setItem("pdd-settings-updated-at", stamp); };
  const logAction = (action: string, detail: string) => { markSettingsChanged(); setLogs(old => [{id:crypto.randomUUID(),at:new Date().toISOString(),action,detail},...old].slice(0,500)); };
  const applyRules = (p: Product) => { const active = rules.filter(r => r.enabled); if (!active.length) return true; const title=p.title.toLocaleLowerCase(); const matching=active.filter(r=>r.keywords.split(/[，,\n]/).map(x=>x.trim().toLocaleLowerCase()).filter(Boolean).some(k=>title.includes(k))); const includes=active.filter(r=>r.action==="include"); return !matching.some(r=>r.action==="exclude") && (!includes.length || matching.some(r=>r.action==="include")); };
  const [cloudUrl, setCloudUrl] = useState(() => {
    const saved = localStorage.getItem(CLOUD_URL_KEY);
    return !saved || ["https://211.101.247.7", "http://127.0.0.1:8787"].includes(saved)
      ? "https://xuanpin.wasapi.cn" : saved;
  });
  const [cloudToken, setCloudToken] = useState("");
  const [cloudBusy, setCloudBusy] = useState(false);
  const [cloudStatus, setCloudStatus] = useState("");
  const [autoSync, setAutoSync] = useState(() => localStorage.getItem(CLOUD_AUTO_KEY) === "true");
  const [syncMinutes, setSyncMinutes] = useState(() => {
    const saved = Number(localStorage.getItem(CLOUD_INTERVAL_KEY));
    return [1, 5, 15, 30].includes(saved) ? saved : 5;
  });
  const [lastSync, setLastSync] = useState(() => localStorage.getItem(CLOUD_LAST_SYNC_KEY) || "");
  const [uploadQueue, setUploadQueue] = useState<Product[]>(loadUploadQueue);
  const [lastUpload, setLastUpload] = useState(() => localStorage.getItem(CLOUD_LAST_UPLOAD_KEY) || "");
  const [uploadRetryAt, setUploadRetryAt] = useState(0);
  const [cloudTokenStored, setCloudTokenStored] = useState(false);
  const [autoRetryTick, setAutoRetryTick] = useState(0);
  const [pool, setPool] = useState<Product[]>(loadPool);
  const cloudRunning = useRef(false);
  const uploadQueueRef = useRef(uploadQueue);
  const uploadInFlight = useRef<{ batchId: string; items: Array<{ product_id?: string; captured_at: string }> } | null>(null);
  const syncData = useRef({ products, pool, rules, logs, settingsUpdatedAt });
  syncData.current = { products, pool, rules, logs, settingsUpdatedAt };
  const activePool = pool.filter((p) => !p.deleted_at);
  const [editing, setEditing] = useState<Product | null>(null);
  const [stores, setStores] = useState<OzonStore[]>(loadStores);
  const [selectedStoreId, setSelectedStoreId] = useState(() => localStorage.getItem("pdd-ozon-selected-store") || "");
  const pendingStoreKey = useRef<{ id: string; apiKey: string } | null>(null);
  const [storeName, setStoreName] = useState("");
  const [ozon, setOzon] = useState({ clientId: "", apiKey: "" });
  const [ozonBusy, setOzonBusy] = useState(false);
  const [ozonStatus, setOzonStatus] = useState("");
  const [submittedTask, setOzonTask] = useState("");
  const [ozonTaskStoreId, setOzonTaskStoreId] = useState("");
  const [warehouses, setWarehouses] = useState<OzonWarehouse[]>([]);
  const [warehouseId, setWarehouseId] = useState(0);
  const [stockQty, setStockQty] = useState(10);
  const [chats, setChats] = useState<OzonChat[]>([]);
  const [unread, setUnread] = useState(0);
  const ozonMessagePoll = useRef(false);
  const ozonTask = (ozonTaskStoreId === selectedStoreId && submittedTask) || String(activePool.find(p => p.ozon_store_id === selectedStoreId && p.ozon_status === "导入中" && p.ozon_task_id)?.ozon_task_id || "");
  const checkOzonStatus = async () => { if (!ozonTask || !selectedStoreId || !ozon.clientId || !ozon.apiKey) { setOzonStatus("当前店铺没有可查询的导入任务。"); return; } setOzonBusy(true); setOzonStatus("正在查询导入状态…"); try { await invoke("ozon_import_status", { clientId: ozon.clientId.trim(), apiKey: ozon.apiKey.trim(), taskId: ozonTask, storeId: selectedStoreId }); } catch (e) { setOzonBusy(false); setOzonStatus(String(e)); } };
  const busy = ["running", "opening", "stopping"].includes(phase);
  useEffect(() => {
    try {
      localStorage.setItem("pdd-products-v1", JSON.stringify(products));
    } catch {
      E("无法保存商品库，请及时导出 CSV");
    }
  }, [products]);
  useEffect(() => { localStorage.setItem("pdd-product-pool-v1", JSON.stringify(pool)); }, [pool]);
  useEffect(() => { localStorage.setItem(OZON_STORES_KEY, JSON.stringify(stores)); }, [stores]);
  useEffect(() => { localStorage.setItem("pdd-ozon-selected-store", selectedStoreId); }, [selectedStoreId]);
  useEffect(() => {
    if (!selectedStoreId) return;
    const store = stores.find((row) => row.id === selectedStoreId);
    if (!store) return;
    let cancelled = false;
    setStoreName(store.name);
    const pending = pendingStoreKey.current;
    if (pending?.id === store.id) {
      // Keep a freshly entered key in memory when Credential Manager is unavailable.
      pendingStoreKey.current = null;
      setOzon({ clientId: store.clientId, apiKey: pending.apiKey });
      return () => { cancelled = true; };
    }
    setOzon({ clientId: store.clientId, apiKey: "" });
    void invoke<string | null>("load_ozon_key", { storeId: store.id }).then((key) => {
      if (!cancelled && key) setOzon({ clientId: store.clientId, apiKey: key });
      else if (!cancelled) setOzonStatus("系统钥匙串中没有该店铺的 Api-Key，请输入后重新保存。");
    }).catch((e) => { if (!cancelled) setOzonStatus(`读取店铺密钥失败：${String(e)}`); });
    return () => { cancelled = true; };
  }, [selectedStoreId, stores]);
  useEffect(() => { localStorage.setItem(CLOUD_AUTO_KEY, String(autoSync)); }, [autoSync]);
  useEffect(() => { localStorage.setItem(CLOUD_INTERVAL_KEY, String(syncMinutes)); }, [syncMinutes]);
  useEffect(() => {
    let cancelled = false;
    void invoke<string | null>("load_cloud_token")
      .then((token) => {
        if (!cancelled && token) {
          setCloudToken(token);
          setCloudTokenStored(true);
        }
      })
      .catch(() => {});
    return () => { cancelled = true; };
  }, []);
  const replaceUploadQueue = (update: (old: Product[]) => Product[]) => {
    setUploadQueue((old) => {
      const next = update(old);
      uploadQueueRef.current = next;
      persistUploadQueue(next);
      return next;
    });
  };
  const enqueueUpload = (item: Product) => {
    if (!item.product_id || !item.captured_at) return;
    replaceUploadQueue((old) => {
      const pending = new Map(old.map((p) => [p.product_id, p]));
      const existing = pending.get(item.product_id);
      if (!existing || Date.parse(item.captured_at) >= Date.parse(existing.captured_at)) {
        pending.set(item.product_id, item);
      }
      return [...pending.values()];
    });
  };
  const saveCloudToken = async () => {
    const token = cloudToken.trim();
    if (!/^[A-Za-z0-9_~-]{32,128}$/.test(token)) {
      setCloudStatus("API 令牌须为 32 至 128 位字母、数字、_、~ 或 -。");
      return;
    }
    try {
      await invoke("save_cloud_token", { token });
      setCloudTokenStored(true);
      setCloudStatus("API 令牌已保存到系统钥匙串；后续启动时自动启用采集上传。");
    } catch (e) {
      setCloudStatus(`令牌保存失败：${String(e)}`);
    }
  };
  const clearCloudToken = async () => {
    try {
      await invoke("delete_cloud_token");
      setCloudTokenStored(false);
      setCloudToken("");
      setCloudStatus("已从系统钥匙串清除 API 令牌；待上传商品仍保留在队列中。");
    } catch (e) {
      setCloudStatus(`令牌清除失败：${String(e)}`);
    }
  };
  const addToPool = () => setPool(old => {
    const m = new Map(old.map(p => [p.product_id || p.product_url, p]));
    products.forEach(p => {
      const key = p.product_id || p.product_url;
      const existing = m.get(key);
      if (!existing) m.set(key, touch({ ...p, ozon_status: "待编辑" }));
      else if (existing.deleted_at) m.set(key, touch({ ...existing, ...p, deleted_at: undefined, ozon_status: "待编辑" }));
    });
    return [...m.values()];
  });
  const submitOzon = async (items: Product[]) => {
    if (!selectedStoreId || !ozon.clientId.trim() || !ozon.apiKey.trim()) { setOzonStatus("请先保存并选择 Ozon 店铺。"); return; }
    if (!items.length) { setOzonStatus("请先将至少一件商品标记为「待上架」。"); return; }
    setOzonBusy(true); setOzonStatus("正在提交商品到 Ozon…");
    try { await invoke("import_ozon", { clientId: ozon.clientId.trim(), apiKey: ozon.apiKey.trim(), items, storeId: selectedStoreId }); }
    catch (e) { setOzonBusy(false); setOzonStatus(String(e)); }
  };
  const saveOzonStore = async () => {
    if (!storeName.trim() || !/^\d{1,20}$/.test(ozon.clientId.trim()) || !ozon.apiKey.trim()) {
      setOzonStatus("请填写店铺名称、数字 Client-Id 和 Api-Key。"); return;
    }
    setOzonBusy(true);
    const apiKey = ozon.apiKey.trim();
    const id = selectedStoreId || createStoreId();
    const store = { id, name: storeName.trim(), clientId: ozon.clientId.trim() };
    pendingStoreKey.current = { id, apiKey };
    setStores((old) => old.some((row) => row.id === id) ? old.map((row) => row.id === id ? store : row) : [...old, store]);
    setSelectedStoreId(id);
    setOzon({ clientId: store.clientId, apiKey });
    try {
      await invoke("save_ozon_key", { storeId: id, apiKey });
      setOzonStatus("店铺已保存，Api-Key 已写入系统钥匙串。请点击「验证连接」。");
    } catch (e) {
      setOzonStatus(`店铺已新增，但 Api-Key 无法写入系统钥匙串：${String(e)}。当前会话仍可使用，重启后需重新输入 Api-Key。`);
    }
    finally { setOzonBusy(false); }
  };
  const runOzonCommand = async (action: string, data: Record<string, unknown> = {}, message = "正在请求 Ozon…") => {
    if (!selectedStoreId || !ozon.clientId.trim() || !ozon.apiKey.trim()) {
      setOzonStatus("请先选择店铺并读取到有效凭证。"); return;
    }
    setOzonBusy(true); setOzonStatus(message);
    try {
      await invoke("ozon_command", { action, storeId: selectedStoreId, clientId: ozon.clientId.trim(), apiKey: ozon.apiKey.trim(), data });
    } catch (e) { setOzonBusy(false); setOzonStatus(String(e)); }
  };
  useEffect(() => {
    if (!selectedStoreId || !ozon.clientId.trim() || !ozon.apiKey.trim() || navigator.onLine === false) return;
    const poll = () => {
      if (ozonMessagePoll.current) return;
      ozonMessagePoll.current = true;
      void invoke("ozon_command", {
      action: "ozon_messages", storeId: selectedStoreId,
      clientId: ozon.clientId.trim(), apiKey: ozon.apiKey.trim(), data: { background: true },
      }).catch(() => { ozonMessagePoll.current = false; });
    };
    const first = window.setTimeout(poll, 2500);
    const timer = window.setInterval(poll, 30000);
    return () => { window.clearTimeout(first); window.clearInterval(timer); };
  }, [selectedStoreId, ozon.clientId, ozon.apiKey]);
  useEffect(() => {
    const p = listen<CollectorEvent>(
      "collector-event",
      ({ payload: e }) => {
        const ev = e.event;
        if (ev === "cloud_error") {
          const failedUpload = uploadInFlight.current;
          cloudRunning.current = false;
          setCloudBusy(false);
          if (failedUpload && e.batch_id === failedUpload.batchId) {
            uploadInFlight.current = null;
            setUploadRetryAt(Date.now() + 15000);
            setCloudStatus(`自动上传失败：${e.message}。${uploadQueueRef.current.length} 件商品保留在待上传队列，将自动重试。`);
          } else {
            setCloudStatus(e.message);
          }
          setAutoRetryTick((tick) => tick + 1);
        } else if (ev === "ozon_error") {
          if (e.background) { ozonMessagePoll.current = false; return; }
          if (e.store_id !== selectedStoreId) return;
          setOzonBusy(false);
          setOzonStatus(e.message);
        } else if (ev === "cloud_uploaded") {
          const completedUpload = uploadInFlight.current;
          cloudRunning.current = false;
          setCloudBusy(false);
          if (completedUpload && e.batch_id === completedUpload.batchId) {
            const sent = new Map(completedUpload.items.map((p) => [p.product_id, p.captured_at]));
            replaceUploadQueue((old) => old.filter((p) => {
              const sentAt = sent.get(p.product_id);
              return !sentAt || Date.parse(p.captured_at) > Date.parse(sentAt);
            }));
            uploadInFlight.current = null;
            setUploadRetryAt(0);
            const uploadedAt = new Date().toISOString();
            setLastUpload(uploadedAt);
            localStorage.setItem(CLOUD_LAST_UPLOAD_KEY, uploadedAt);
            setCloudStatus(`自动上传完成：${e.count} 件（云端新增或更新 ${e.changed} 件），待上传队列已更新。`);
          } else {
            setCloudStatus(`已提交 ${e.count} 件，云端新增或更新 ${e.changed} 件`);
          }
        } else if (ev === "cloud_downloaded") {
          cloudRunning.current = false;
          setCloudBusy(false);
          A(old => mergeCloudProducts(old, e.items));
          setCloudStatus(`已拉取最近 ${e.items.length} 件；云端共 ${e.total} 件`);
        } else if (ev === "cloud_synced") {
          cloudRunning.current = false;
          setCloudBusy(false);
          A(old => mergeCloudProducts(old, e.products));
          setPool(old => mergeCloudPool(old, e.pool));
          setRules(e.settings.selection_rules || []);
          setLogs(old => [...new Map([...old, ...(e.settings.work_logs || [])].map(x => [x.id,x])).values()].sort((a,b)=>b.at.localeCompare(a.at)).slice(0,500));
          setSettingsUpdatedAt(e.settings.updated_at);
          localStorage.setItem("pdd-settings-updated-at", e.settings.updated_at);
          setLastSync(e.synced_at);
          localStorage.setItem(CLOUD_LAST_SYNC_KEY, e.synced_at);
          setCloudStatus(`双向同步完成：商品库 ${e.product_total} 件，商品池 ${e.pool_total} 条；本次更新商品 ${e.product_changed} 件、商品池 ${e.pool_changed} 条`);
        } else if (ev === "ozon_submitted") {
          if (e.store_id !== selectedStoreId) return;
          setOzonBusy(false); logAction("Ozon提交商品", `${e.count} 件，任务 ${e.task_id}`); setOzonTask(String(e.task_id)); setOzonTaskStoreId(e.store_id); setOzonStatus(`已提交 ${e.count} 件，任务 ID：${e.task_id}。请查询任务结果。`);
          const submittedOffers = new Set(e.offer_ids);
          setPool(old => old.map(p => submittedOffers.has(p.offer_id || p.product_id || "") && !p.ozon_store_id
            ? touch({ ...p, ozon_status: "导入中", ozon_task_id: e.task_id, ozon_store_id: e.store_id }) : p));
        } else if (ev === "ozon_task_status") {
          if (e.store_id !== selectedStoreId) return;
          setOzonBusy(false);
          setOzonStatus((e.result.items || []).map(x => `${x.offer_id}: ${x.status}${x.product_id ? ` (product_id ${x.product_id})` : ""}${x.errors?.length ? ` — ${x.errors.map(y => y.message || `attribute ${y.attribute_id}`).join("; ")}` : ""}`).join("\n") || `任务 ${e.task_id} 暂无商品状态`);
          const byOffer = new Map((e.result.items || []).map(x => [x.offer_id, x]));
          setPool(old => old.map(p => {
            const r = byOffer.get(p.offer_id || p.product_id || "");
            if (!r || p.ozon_store_id !== e.store_id || p.ozon_task_id !== Number(e.task_id)) return p;
            const status = r.status === "imported" || r.status === "skipped" ? "已创建" : r.status === "failed" ? "导入失败" : "导入中";
            return touch({ ...p, ozon_status: status, ozon_import_status: r.status, ozon_product_id: r.product_id || p.ozon_product_id, ozon_store_id: e.store_id });
          }));
        } else if (ev === "ozon_validated") {
          if (e.store_id !== selectedStoreId) return;
          setOzonBusy(false);
          setOzonStatus(e.valid ? "连接验证成功，Ozon 凭证和商品接口可用。" : "连接验证未通过，请检查 Client-Id 和 Api-Key。");
        } else if (ev === "ozon_warehouses") {
          if (e.store_id !== selectedStoreId) return;
          setOzonBusy(false); setWarehouses(e.warehouses);
          setWarehouseId(old => e.warehouses.some(w => w.warehouse_id === old) ? old : (e.warehouses[0]?.warehouse_id || 0));
          setOzonStatus(`已读取 ${e.warehouses.length} 个 FBS/rFBS 仓库。`);
        } else if (ev === "ozon_archive_result") {
          if (e.store_id !== selectedStoreId) return;
          setOzonBusy(false); setOzonStatus(e.success ? (e.archived ? "归档下架已提交。" : "恢复上架已提交。") : "Ozon 未接受操作，请稍后查询商品状态。");
          if (e.success) logAction(e.archived ? "Ozon归档下架" : "Ozon恢复商品", `${e.product_ids.length} 件`);
          if (e.success) setPool(old => old.map(p => p.ozon_store_id === e.store_id && p.ozon_product_id && e.product_ids.includes(p.ozon_product_id)
            ? touch({ ...p, ozon_status: e.archived ? "已归档" : "已创建" }) : p));
        } else if (ev === "ozon_stock_result") {
          if (e.store_id !== selectedStoreId) return;
          setOzonBusy(false);
          const okIds = e.items.filter(x => x.updated).map(x => x.product_id);
          const failed = e.items.filter(x => !x.updated).length;
          setPool(old => old.map(p => p.ozon_store_id === e.store_id && p.ozon_product_id && okIds.includes(p.ozon_product_id)
            ? touch({ ...p, ozon_status: e.stock > 0 ? "已入库" : "已创建" }) : p));
          logAction("Ozon更新库存", `${okIds.length} 件成功，库存 ${e.stock}`);
          setOzonStatus(`库存已更新：成功 ${okIds.length} 件${failed ? `，失败 ${failed} 件` : ""}。`);
        } else if (ev === "ozon_messages") {
          if (e.background) ozonMessagePoll.current = false;
          if (e.store_id !== selectedStoreId) return;
          setChats(e.chats); setUnread(e.unread);
          if (!e.background) { setOzonBusy(false); setOzonStatus(`已接收 ${e.chats.length} 个聊天，未读 ${e.unread} 条。`); }
        } else if (ev === "browser_ready") {
          Q("ready");
          S(e.message);
        } else if (ev === "checkpoint_available") {
          setCheckpoint({ run_id: e.run_id, keyword: e.keyword || "", next_page: e.next_page,
            total_received: e.total_received, reason: e.reason });
        } else if (ev === "ready") {
        } else if (ev === "started") {
          Q((phase) => (phase === "stopping" ? phase : "running"));
          S((message) => message === "正在停止采集" ? message : "采集任务已启动");
        } else if (ev === "product_collected") {
          const item = e.product;
          if (applyRules(item)) {
            A((old) => [...old.filter((x) => x.product_id !== item.product_id), item]);
            enqueueUpload(item);
          } else { logAction("规则筛选", `排除商品：${item.title}`); }
          S(`已读取 ${e.current}/${e.total}：${e.title}`);
        } else if (ev === "page_started") S(`正在读取${e.keyword ? `「${e.keyword}」搜索结果` : "当前商品列表"}第 ${e.page} 页`);
        else if (ev === "warning") S(e.message);
        else if (ev === "completed") {
          Q(e.reason === "browser_disconnected" ? "idle" : "ready");
          logAction(e.reason === "browser_disconnected" ? "Edge 连接断开" : "采集完成", `本轮取得 ${e.count} 件，${e.reason}`);
          if (e.resumable && e.next_page && e.total_received !== undefined) {
            setCheckpoint({ run_id: "", keyword: e.keyword || "", next_page: e.next_page,
              total_received: e.total_received, reason: e.reason });
          } else if (e.reason !== "browser_disconnected") {
            setCheckpoint(null);
          }
          S(
            (
              {
                stopped: `已停止，本轮取得 ${e.count} 件；断点已保存，可点击「继续采集」`,
                login: `${e.resumable ? "采集已暂停，断点已保存。" : "读取已停止。"}请在采集窗口完成拼多多官方登录；若提示「Token 不合法」，请从批发首页重新进入登录流程。确认能打开商品页后${e.resumable ? "点击「继续采集」" : "重新读取"}。`,
                verification: "检测到登录或安全验证；断点已保存。请人工处理后点击「继续采集」",
                no_links: "列表未识别到商品卡片；请确认页面已加载完成并登录拼多多后重试",
                not_listing: "当前是商品详情页。请先在 Edge 打开品类列表，或点「读取当前页」",
                unexpected: "页面异常跳转或商品 ID 不一致；已暂停，请人工检查后继续",
                unavailable: "商品不可用",
                browser_disconnected: e.resumable
                  ? "Edge 连接已断开，断点已保存。请点击「打开 Edge」，检查登录状态后点击「继续采集」。"
                  : "Edge 连接已断开。请点击「打开 Edge」重新连接。",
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
          cloudRunning.current = false;
          if (uploadInFlight.current) {
            uploadInFlight.current = null;
            setUploadRetryAt(Date.now() + 5000);
          }
          setCloudBusy(false);
          Q("idle");
          S(e.message);
        }
      },
    );
    void p.catch(() => E("请在 Tauri 桌面应用中运行，网页预览不支持采集。"));
    void p.then(() => invoke("collector_checkpoint")).catch(() => {});
    return () => {
      void p.then((f) => f()).catch(() => {});
    };
  }, []);
  const start = async (mode: "input" | "detail" | "list" = "input") => {
    const currentPage = mode === "detail";
    E("");
    if (!currentPage) setCheckpoint(null);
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
  const resume = async () => {
    if (!checkpoint) return;
    E("");
    Q("running");
    try {
      await invoke("resume_collector");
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
  const uploadQueuedProducts = async () => {
    if (cloudRunning.current || navigator.onLine === false) return;
    const token = cloudToken.trim();
    const base = cloudUrl.trim();
    if (!token || !base) return;
    const pending = uploadQueueRef.current
      .filter((p) => p.product_id && p.captured_at)
      .slice(0, 50);
    if (!pending.length) return;
    const batchId = globalThis.crypto?.randomUUID?.() || `upload_${Date.now()}`;
    cloudRunning.current = true;
    uploadInFlight.current = {
      batchId,
      items: pending.map((p) => ({ product_id: p.product_id, captured_at: p.captured_at })),
    };
    setCloudBusy(true);
    setCloudStatus(`正在自动上传 ${pending.length} 件采集商品…`);
    try {
      localStorage.setItem(CLOUD_URL_KEY, base);
      await invoke("sync_cloud", {
        operation: "upload", base, token, items: pending, pool: [], batchId,
      });
    } catch (e) {
      cloudRunning.current = false;
      uploadInFlight.current = null;
      setCloudBusy(false);
      setUploadRetryAt(Date.now() + 15000);
      setCloudStatus(`自动上传未启动：${String(e)}。商品保留在队列中，将自动重试。`);
    }
  };
  useEffect(() => {
    if (!uploadQueue.length || cloudBusy || cloudRunning.current || !cloudToken.trim() || !cloudUrl.trim()) return;
    const delay = Math.max(700, uploadRetryAt - Date.now());
    const run = () => void uploadQueuedProducts();
    window.addEventListener("online", run);
    if (navigator.onLine === false) {
      return () => { window.removeEventListener("online", run); };
    }
    const timer = window.setTimeout(run, delay);
    return () => {
      window.clearTimeout(timer);
      window.removeEventListener("online", run);
    };
    // 自动上传直接读取最新队列；队列变化会重新安排下一批。
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [uploadQueue, cloudBusy, cloudToken, cloudUrl, uploadRetryAt]);
  const syncCloud = async (operation: "upload" | "download" | "sync") => {
    if (cloudRunning.current) return;
    if (navigator.onLine === false) {
      setCloudStatus("当前离线，联网后会自动继续同步");
      if (autoSync) setAutoRetryTick((tick) => tick + 1);
      return;
    }
    cloudRunning.current = true;
    setCloudBusy(true);
    setCloudStatus(operation === "upload" ? "正在上传…" : operation === "download" ? "正在拉取…" : "正在双向同步商品库和商品池…");
    try {
      localStorage.setItem(CLOUD_URL_KEY, cloudUrl.trim());
      const latest = syncData.current;
      const poolRecords = latest.pool.map((p) => {
        const { updated_at, deleted_at, ...payload } = p;
        return {
          product_id: p.product_id,
          updated_at: updated_at || p.captured_at,
          deleted: Boolean(deleted_at),
          payload: deleted_at ? {} : payload,
        };
      }).filter((record) => record.product_id);
      await invoke("sync_cloud", {
        operation, base: cloudUrl.trim(), token: cloudToken.trim(),
        items: operation === "upload" ? latest.products : operation === "sync" ? latest.products : [],
        pool: operation === "sync" ? poolRecords : [],
        settings: { updated_at: latest.settingsUpdatedAt, selection_rules: latest.rules, work_logs: latest.logs.slice(0,500) },
        batchId: null,
      });
    } catch (e) {
      cloudRunning.current = false;
      setCloudBusy(false);
      setCloudStatus(String(e));
    }
  };
  useEffect(() => {
    if (!autoSync || !cloudToken.trim() || !cloudUrl.trim()) return;
    const run = () => void syncCloud("sync");
    const startup = window.setTimeout(run, autoRetryTick ? 15000 : 2000);
    const timer = window.setInterval(run, syncMinutes * 60 * 1000);
    window.addEventListener("online", run);
    return () => {
      window.clearTimeout(startup);
      window.clearInterval(timer);
      window.removeEventListener("online", run);
    };
    // 商品和商品池通过 ref 读取最新值，避免每次同步结果返回后立即再次触发。
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [autoSync, syncMinutes, cloudToken, cloudUrl, autoRetryTick]);
  useEffect(() => {
    if (!autoSync || !cloudToken.trim() || !cloudUrl.trim()) return;
    const timer = window.setTimeout(() => void syncCloud('sync'), 1200);
    return () => window.clearTimeout(timer);
  }, [rules, logs, settingsUpdatedAt]);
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
            <i>{x === "采集工作台" ? "⌕" : x === "采集结果" ? "▦" : x === "商品池" ? "✦" : x.startsWith("Ozon") ? "◈" : x === "选品规则" ? "⚙" : x === "工作日志" ? "☷" : "ⓘ"}</i>
            {x}
          </button>
        ))}
        <button className="nav" onClick={() => void syncCloud("sync")} disabled={cloudBusy || !cloudToken.trim()} title="从云端刷新商品和商品池"><i>↻</i>刷新云端</button>
        <button className="nav" onClick={() => T("云端同步")}><i>⚙</i>云同步设置</button>
        <div className="aside-bottom">
          <b>{uploadQueue.length ? `待上传 ${uploadQueue.length} 件` : cloudToken.trim() ? "自动上传已启用" : "自动上传待配置"}</b>
          <small>云端 211.101.247.7</small>
        </div>
      </aside>
      <main>
        <header>
          <div>
            <div className="eyebrow">PINDUODUO · PRODUCT RESEARCH</div>
            <h1>{tab}</h1>
          </div>
          <div className="header-status" role="status">
            <span className={busy || cloudBusy ? "pulse" : ""} />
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
                  拼多多商品详情页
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
                {checkpoint && (
                  <div className="checkpoint-card" role="status">
                    <b>发现可继续的采集断点</b>
                    <span>
                      {checkpoint.keyword ? `关键词「${checkpoint.keyword}」` : "当前任务"}
                      ，第 {checkpoint.next_page} 页，已取得 {checkpoint.total_received} 件。
                      {phase === "ready"
                        ? "请确认已在 Edge 完成人工处理后点击「继续采集」。"
                        : "请先点击「打开 Edge 并登录」，人工处理当前页面后再继续。"}
                    </span>
                  </div>
                )}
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
                    className="secondary resume"
                    disabled={busy || phase !== "ready" || !checkpoint}
                    onClick={() => void resume()}
                  >
                    继续采集
                  </button>
                  <button
                    className="secondary"
                    disabled={phase !== "ready"}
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
                  通过 Selenium 读取拼多多批发站已渲染的页面内容。可输入多个品类名称或商品链接；遇到登录和验证会停下等待人工处理。商品详情链接优先于搜索词。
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
                    ["06", "商品属性", "页面已展开的品牌、材质与规格"],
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
                    只整理普通用户页面已渲染的商品信息。Selenium 读取页面结构中的链接、文字、属性和原图；需要登录、验证时由用户在 Edge 中处理，不绕过验证、不调用未公开接口。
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
        {tab === "Ozon店铺管理" && <OzonStoreManager stores={stores} selectedStoreId={selectedStoreId} storeName={storeName} setStoreName={setStoreName} ozon={ozon} setOzon={setOzon} busy={ozonBusy} status={ozonStatus} onNew={() => { setOzonTask(""); setOzonTaskStoreId(""); setSelectedStoreId(""); setStoreName(""); setOzon({clientId:"",apiKey:""}); setOzonStatus("新增店铺：填写店铺名称、Client-Id、Api-Key 后保存。"); }} onSelect={id=>{setSelectedStoreId(id);setStoreName(stores.find(x=>x.id===id)?.name||"");setOzonTask("");setOzonTaskStoreId("");setWarehouses([]);setWarehouseId(0);setChats([]);setUnread(0);}} onSave={() => void saveOzonStore()} onValidate={() => void runOzonCommand("ozon_validate", {}, "正在验证 Ozon 店铺连接…")} onDelete={id=>{if(!confirm("删除该店铺在本机保存的连接信息？已上架商品记录不会删除。"))return;void invoke("delete_ozon_key",{storeId:id}).catch(()=>{});setStores(old=>old.filter(x=>x.id!==id));if(selectedStoreId===id){setSelectedStoreId("");setStoreName("");setOzon({clientId:"",apiKey:""});}logAction("删除Ozon店铺",stores.find(x=>x.id===id)?.name||id);}} />}

        {tab === "商品池" && <ProductPool pool={activePool} onEdit={setEditing} onRemove={id => setPool(old => old.map(p => p.product_id === id ? touch(p, true) : p))} ozon={ozon} setOzon={setOzon} busy={ozonBusy} status={ozonStatus} taskId={ozonTask} onCheck={() => void checkOzonStatus()} onSubmit={() => void submitOzon(activePool.filter(p => p.ozon_status === "待上架" && !p.ozon_store_id))} onMark={id => setPool(old => old.map(p => p.product_id === id ? touch({ ...p, ozon_status: p.ozon_status === "待上架" ? "待编辑" : "待上架" }) : p))} stores={stores} selectedStoreId={selectedStoreId} storeName={storeName} setStoreName={setStoreName} onSelectStore={id => { setOzonTask(""); setOzonTaskStoreId(""); setWarehouses([]); setWarehouseId(0); setChats([]); setUnread(0); setSelectedStoreId(id); }} onNewStore={() => { setOzonTask(""); setOzonTaskStoreId(""); setSelectedStoreId(""); setStoreName(""); setOzon({clientId:"",apiKey:""}); setWarehouses([]); setWarehouseId(0); setChats([]); setUnread(0); setOzonStatus("已进入新增店铺模式。请填写店铺名称、Client-Id 和 Api-Key，再点击「保存到钥匙串」。"); }} onSaveStore={() => void saveOzonStore()} onValidate={() => void runOzonCommand("ozon_validate", {}, "正在验证 Ozon 店铺连接…")} onWarehouses={() => void runOzonCommand("ozon_warehouses", {}, "正在读取 Ozon 仓库…")} warehouses={warehouses} warehouseId={warehouseId} setWarehouseId={setWarehouseId} stockQty={stockQty} setStockQty={setStockQty} onArchive={(items, archive) => void runOzonCommand("ozon_archive", { productIds: items.map(p => p.ozon_product_id), archive }, archive ? "正在归档下架…" : "正在恢复商品…")} onStock={items => void runOzonCommand("ozon_stock", { items, warehouseId, stock: stockQty }, "正在更新库存…")} chats={chats} unread={unread} onMessages={() => void runOzonCommand("ozon_messages", {}, "正在接收 Ozon 官方聊天消息…")} />}
        {tab === "Ozon上架" && <ProductPool pool={activePool.filter(p => !p.ozon_product_id)} onEdit={setEditing} onRemove={id => setPool(old => old.map(p => p.product_id === id ? touch(p, true) : p))} ozon={ozon} setOzon={setOzon} busy={ozonBusy} status={ozonStatus} taskId={ozonTask} onCheck={() => void checkOzonStatus()} onSubmit={() => void submitOzon(activePool.filter(p => p.ozon_status === "待上架" && !p.ozon_store_id))} onMark={id => setPool(old => old.map(p => p.product_id === id ? touch({ ...p, ozon_status: p.ozon_status === "待上架" ? "待编辑" : "待上架" }) : p))} stores={stores} selectedStoreId={selectedStoreId} storeName={storeName} setStoreName={setStoreName} onSelectStore={id => { setOzonTask(""); setOzonTaskStoreId(""); setWarehouses([]); setWarehouseId(0); setChats([]); setUnread(0); setSelectedStoreId(id); }} onNewStore={() => { setOzonTask(""); setOzonTaskStoreId(""); setSelectedStoreId(""); setStoreName(""); setOzon({clientId:"",apiKey:""}); setWarehouses([]); setWarehouseId(0); setChats([]); setUnread(0); setOzonStatus("已进入新增店铺模式。请填写店铺名称、Client-Id 和 Api-Key，再点击「保存到钥匙串」。"); }} onSaveStore={() => void saveOzonStore()} onValidate={() => void runOzonCommand("ozon_validate", {}, "正在验证 Ozon 店铺连接…")} onWarehouses={() => void runOzonCommand("ozon_warehouses", {}, "正在读取 Ozon 仓库…")} warehouses={warehouses} warehouseId={warehouseId} setWarehouseId={setWarehouseId} stockQty={stockQty} setStockQty={setStockQty} onArchive={(items, archive) => void runOzonCommand("ozon_archive", { productIds: items.map(p => p.ozon_product_id), archive }, "正在归档下架…")} onStock={items => void runOzonCommand("ozon_stock", { items, warehouseId, stock: stockQty }, "正在更新库存…")} chats={chats} unread={unread} onMessages={() => void runOzonCommand("ozon_messages", {}, "正在接收聊天消息…")}  manageStores={false}/>}
        {tab === "Ozon下架" && <ProductPool pool={activePool.filter(p => p.ozon_product_id)} onEdit={setEditing} onRemove={id => setPool(old => old.map(p => p.product_id === id ? touch(p, true) : p))} ozon={ozon} setOzon={setOzon} busy={ozonBusy} status={ozonStatus} taskId={ozonTask} onCheck={() => void checkOzonStatus()} onSubmit={() => void submitOzon(activePool.filter(p => p.ozon_status === "待上架" && !p.ozon_store_id))} onMark={id => setPool(old => old.map(p => p.product_id === id ? touch({ ...p, ozon_status: p.ozon_status === "待上架" ? "待编辑" : "待上架" }) : p))} stores={stores} selectedStoreId={selectedStoreId} storeName={storeName} setStoreName={setStoreName} onSelectStore={id => { setOzonTask(""); setOzonTaskStoreId(""); setWarehouses([]); setWarehouseId(0); setChats([]); setUnread(0); setSelectedStoreId(id); }} onNewStore={() => { setOzonTask(""); setOzonTaskStoreId(""); setSelectedStoreId(""); setStoreName(""); setOzon({clientId:"",apiKey:""}); setWarehouses([]); setWarehouseId(0); setChats([]); setUnread(0); setOzonStatus("已进入新增店铺模式。请填写店铺名称、Client-Id 和 Api-Key，再点击「保存到钥匙串」。"); }} onSaveStore={() => void saveOzonStore()} onValidate={() => void runOzonCommand("ozon_validate")} onWarehouses={() => void runOzonCommand("ozon_warehouses")} warehouses={warehouses} warehouseId={warehouseId} setWarehouseId={setWarehouseId} stockQty={stockQty} setStockQty={setStockQty} onArchive={(items, archive) => void runOzonCommand("ozon_archive", { productIds: items.map(p => p.ozon_product_id), archive }, archive ? "正在归档下架…" : "正在恢复商品…")} onStock={items => void runOzonCommand("ozon_stock", { items, warehouseId, stock: stockQty })} chats={chats} unread={unread} onMessages={() => void runOzonCommand("ozon_messages")}  manageStores={false}/>}
        {tab === "工作日志" && <section className="panel results"><div className="panel-heading"><div><b>关键操作日志</b><small>最多保留 500 条，并随云端同步</small></div><button className="copy-link" onClick={()=>{if(confirm("清空本机工作日志？"))setLogs([])}}>清空本机日志</button></div>{logs.length ? logs.map(x=><article className="chat-card" key={x.id}><b>{x.action}</b><small>{new Date(x.at).toLocaleString()}</small><p>{x.detail}</p></article>) : <div className="empty"><b>暂无关键操作记录</b></div>}</section>}
        {tab === "选品规则" && <section className="panel form-panel"><div className="panel-heading"><div><b>选品规则</b><small>采集到的标题按关键词自动筛选，空规则时不筛选</small></div><button className="secondary" onClick={()=>setRuleDraft({id:"",name:"",keywords:"",action:"include",enabled:true})}>新建规则</button></div><div className="ozon-fields"><label>规则名称<input value={ruleDraft.name} onChange={e=>setRuleDraft({...ruleDraft,name:e.target.value})}/></label><label>关键词（逗号/换行分隔）<input value={ruleDraft.keywords} onChange={e=>setRuleDraft({...ruleDraft,keywords:e.target.value})}/></label><label>匹配方式<select value={ruleDraft.action} onChange={e=>setRuleDraft({...ruleDraft,action:e.target.value as "include"|"exclude"})}><option value="include">命中才保留</option><option value="exclude">命中时排除</option></select></label></div><div className="actions"><button className="primary" disabled={!ruleDraft.name.trim()||!ruleDraft.keywords.trim()} onClick={()=>{const id=ruleDraft.id||crypto.randomUUID();setRules(old=>[...old.filter(r=>r.id!==id),{...ruleDraft,id}]);markSettingsChanged();logAction(ruleDraft.id?"修改选品规则":"新增选品规则",`${ruleDraft.name}：${ruleDraft.keywords}`);setRuleDraft({id:"",name:"",keywords:"",action:"include",enabled:true})}}>保存规则</button><button className="secondary" onClick={()=>{setRules([]);markSettingsChanged();logAction("清空选品规则","已删除全部规则")}}>清空规则</button></div>{rules.map(r=><article className="chat-card" key={r.id}><b>{r.name}</b><p>{r.action==="include"?"保留命中":"排除命中"}：{r.keywords}</p><div className="actions"><button className="secondary" onClick={()=>setRuleDraft(r)}>编辑</button><button className="secondary" onClick={()=>{setRules(old=>old.map(x=>x.id===r.id?{...x,enabled:!x.enabled}:x));markSettingsChanged();logAction(r.enabled?"停用选品规则":"启用选品规则",r.name)}}>{r.enabled?"停用":"启用"}</button><button className="copy-link" onClick={()=>{setRules(old=>old.filter(x=>x.id!==r.id));logAction("删除选品规则",r.name)}}>删除</button></div></article>)}</section>}
        {tab === "云端同步" && (
          <section className="panel form-panel">
            <div className="panel-heading">
              <div>
                <b>采集自动上传与云同步</b>
                <small>云服务器：211.101.247.7 · API：xuanpin.wasapi.cn</small>
              </div>
              <span className="tag">{uploadQueue.length ? `待上传 ${uploadQueue.length}` : cloudToken.trim() ? "自动上传已启用" : "需配置令牌"}</span>
            </div>
            <label className="field-title" htmlFor="cloud-url">API 地址</label>
            <input id="cloud-url" value={cloudUrl} onChange={e => setCloudUrl(e.target.value)} disabled={cloudBusy} />
            <label className="field-title" htmlFor="cloud-token">云端 API 令牌{cloudTokenStored ? "（已存入系统钥匙串）" : "（尚未保存）"}</label>
            <input id="cloud-token" type="password" autoComplete="off" value={cloudToken} onChange={e => setCloudToken(e.target.value)} disabled={cloudBusy} />
            <div className="actions">
              <button className="primary" disabled={!cloudToken.trim() || !/^[A-Za-z0-9_~-]{32,128}$/.test(cloudToken.trim())} onClick={() => void saveCloudToken()}>保存令牌并启用自动上传</button>
              {cloudTokenStored && <button className="secondary" disabled={cloudBusy} onClick={() => void clearCloudToken()}>清除已保存令牌</button>}
            </div>
            <div className="actions">
              <button className="primary" disabled={cloudBusy || !cloudToken.trim() || !cloudUrl.trim()} onClick={() => void syncCloud("sync")}>立即双向同步</button>
              <button className="secondary" disabled={cloudBusy || !cloudToken.trim() || !cloudUrl.trim() || (!products.length && !uploadQueue.length)} onClick={() => void syncCloud("upload")}>上传本地商品</button>
              <button className="secondary" disabled={cloudBusy || !cloudToken.trim() || !cloudUrl.trim()} onClick={() => void syncCloud("download")}>拉取最近商品</button>
            </div>
            <p role="status">{cloudStatus}</p>
            <div className="auto-sync">
              <label><input type="checkbox" checked={autoSync} onChange={e => setAutoSync(e.target.checked)} /> 自动双向同步商品库和商品池</label>
              <label>每隔
                <select value={syncMinutes} onChange={e => setSyncMinutes(Number(e.target.value))} disabled={!autoSync}>
                  {[1, 5, 15, 30].map(minutes => <option key={minutes} value={minutes}>{minutes} 分钟</option>)}
                </select>
              </label>
            </div>
            <small className="hint">新采集商品会立即进入待上传队列，每批最多 50 件；上传失败或离线时保留队列，并在联网后自动重试。令牌使用系统钥匙串保存，不会写入商品数据或云端。{lastUpload && ` 上次自动上传：${new Date(lastUpload).toLocaleString()}。`}{lastSync && ` 上次双向同步：${new Date(lastSync).toLocaleString()}。`}</small>
          </section>
        )}
        {tab === "使用说明" && (
          <section className="panel help">
            <h2>使用流程</h2>
            <ol>
              <li>打开 Edge 并登录拼多多。</li>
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
      {editing && <EditProduct item={editing} onChange={setEditing} onSave={p => { setPool(old => old.map(x => x.product_id === p.product_id ? touch(p, false) : x)); setEditing(null); }} onClose={() => setEditing(null)} onImage={file => { const reader = new FileReader(); reader.onload = () => setEditing(old => old ? { ...old, image_url: String(reader.result) } : old); reader.readAsDataURL(file); }} />}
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

function OzonStoreManager({stores,selectedStoreId,storeName,setStoreName,ozon,setOzon,busy,status,onNew,onSelect,onSave,onValidate,onDelete}:{stores:OzonStore[];selectedStoreId:string;storeName:string;setStoreName:(v:string)=>void;ozon:{clientId:string;apiKey:string};setOzon:(v:{clientId:string;apiKey:string})=>void;busy:boolean;status:string;onNew:()=>void;onSelect:(id:string)=>void;onSave:()=>void;onValidate:()=>void;onDelete:(id:string)=>void}) {
  return <>
    <section className="panel form-panel"><div className="panel-heading"><div><b>Ozon 店铺管理</b><small>{stores.length} 个已保存店铺 · Api-Key 安全保存在本机钥匙串</small></div><button className="primary" onClick={onNew}>＋ 新增店铺</button></div>
      {!stores.length ? <div className="empty"><span>◈</span><b>还没有添加 Ozon 店铺</b><small>添加后即可在上架和下架页面选择店铺</small></div> : <div className="store-list">{stores.map(store=><article className="chat-card" key={store.id}><b>{store.name}</b><small>Client-Id：{store.clientId}{selectedStoreId===store.id?" · 当前选中":""}</small><div className="actions"><button className="secondary" onClick={()=>onSelect(store.id)}>选择/编辑</button><button className="secondary" disabled={busy||selectedStoreId!==store.id||!ozon.apiKey} onClick={onValidate}>验证连接</button><button className="copy-link" onClick={()=>onDelete(store.id)}>删除</button></div></article>)}</div>}
    </section>
    <section className="panel form-panel"><div className="panel-heading"><div><b>{selectedStoreId?"编辑店铺信息":"新增 Ozon 店铺"}</b><small>保存后显示在上方店铺列表中</small></div><span className="tag">Seller API</span></div><div className="ozon-fields"><label>店铺名称<input value={storeName} onChange={e=>setStoreName(e.target.value)} placeholder="例如：俄罗斯家居店"/></label><label>Client-Id<input readOnly={!!selectedStoreId} value={ozon.clientId} onChange={e=>setOzon({...ozon,clientId:e.target.value})} placeholder="数字 Client-Id"/></label><label>Api-Key<input type="password" autoComplete="off" value={ozon.apiKey} onChange={e=>setOzon({...ozon,apiKey:e.target.value})} placeholder={selectedStoreId?"留空则保留已存密钥":"Ozon Seller API 密钥"}/></label></div><div className="actions"><button className="primary" disabled={busy||!storeName.trim()||!ozon.clientId.trim()||!ozon.apiKey.trim()} onClick={onSave}>保存店铺与凭证</button><button className="secondary" onClick={onNew}>清空并新增</button></div><p className="ozon-status" role="status">{status||"店铺清单保存在本机，密钥不会显示在列表中。"}</p></section>
  </>;
}

function ProductPool({ pool, onEdit, onRemove, ozon, setOzon, busy, status, taskId, onCheck, onSubmit, onMark, stores, selectedStoreId, storeName, setStoreName, onSelectStore, onNewStore, onSaveStore, onValidate, onWarehouses, warehouses, warehouseId, setWarehouseId, stockQty, setStockQty, onArchive, onStock, chats, unread, onMessages, manageStores = true }: {
  pool: Product[]; onEdit: (p: Product) => void; onRemove: (id?: string) => void;
  ozon: {clientId:string;apiKey:string}; setOzon: (v: {clientId:string;apiKey:string}) => void;
  busy: boolean; status: string; taskId: string; onCheck: () => void; onSubmit: () => void; onMark: (id?: string) => void;
  stores: OzonStore[]; selectedStoreId: string; storeName: string; setStoreName: (v: string) => void;
  onSelectStore: (id: string) => void; onNewStore: () => void; onSaveStore: () => void; onValidate: () => void;
  onWarehouses: () => void; warehouses: OzonWarehouse[]; warehouseId: number; setWarehouseId: (v: number) => void;
  stockQty: number; setStockQty: (v: number) => void;
  onArchive: (items: Product[], archive: boolean) => void; onStock: (items: Product[]) => void;
  chats: OzonChat[]; unread: number; onMessages: () => void; manageStores?: boolean;
}) {
  const ready = pool.filter(p => p.ozon_status === "待上架" && !p.ozon_store_id).length;
  const stockReady = pool.filter(p => p.ozon_product_id && p.ozon_store_id === selectedStoreId && p.ozon_status !== "已归档");
  return <>
    {manageStores && <section className="panel form-panel">
      <div className="panel-heading"><div><b>Ozon 多店铺管理</b><small>店铺信息保存在本机，Api-Key 保存在系统钥匙串</small></div><span className="tag">Seller API</span></div>
      <div className="ozon-fields">
        <label>当前店铺<select disabled={busy} value={selectedStoreId} onChange={e => e.target.value ? onSelectStore(e.target.value) : onNewStore()}><option value="">＋ 新增店铺</option>{stores.map(store => <option key={store.id} value={store.id}>{store.name} · {store.clientId}</option>)}</select></label>
        <label>店铺名称<input value={storeName} onChange={e => setStoreName(e.target.value)} placeholder="例如：俄罗斯家居店" /></label>
        <label>Client-Id<input readOnly={!!selectedStoreId} value={ozon.clientId} onChange={e => setOzon({...ozon,clientId:e.target.value})} placeholder="数字 Client-Id" /></label>
        <label>Api-Key<input type="password" autoComplete="off" value={ozon.apiKey} onChange={e => setOzon({...ozon,apiKey:e.target.value})} placeholder="Ozon Seller API 密钥" /></label>
      </div>
      <div className="actions">
        <button className="secondary" onClick={onNewStore}>新增店铺</button>
        <button className="secondary" disabled={busy || !storeName.trim() || !ozon.clientId.trim() || !ozon.apiKey.trim()} onClick={onSaveStore}>保存到钥匙串</button>
        <button className="secondary" disabled={busy || !selectedStoreId} onClick={onValidate}>验证连接</button>
      </div>
      <div className="actions">
        <button className="primary" disabled={busy || !ready || !selectedStoreId} onClick={onSubmit}>提交创建/更新 · {ready} 件</button>
        <button className="secondary" disabled={busy || !taskId} onClick={onCheck}>查询导入状态</button>
      </div>
      <p className="ozon-status" role="status">{status || "先添加并验证 Ozon 店铺，再将商品提交到 Ozon。"}</p>
      {taskId && <small className="hint">最近导入任务 ID：{taskId}。导入成功只代表商品卡片已创建，仍需配置仓库库存。</small>}
    </section>}
    <section className="panel form-panel">
      <div className="panel-heading"><div><b>库存上架与归档下架</b><small>需要商品已有 Ozon product_id</small></div><span className="tag">商品操作</span></div>
      <div className="ozon-fields">
        <label>发货仓库<select value={warehouseId} onChange={e => setWarehouseId(Number(e.target.value))}><option value={0}>先读取仓库</option>{warehouses.map(w => <option key={w.warehouse_id} value={w.warehouse_id}>{w.name} · {w.status}{w.is_rfbs ? " · rFBS" : ""}</option>)}</select></label>
        <label>库存数量<input type="number" min={0} max={1000000} value={stockQty} onChange={e => setStockQty(Math.max(0, Number(e.target.value) || 0))} /></label>
      </div>
      <div className="actions">
        <button className="secondary" disabled={busy || !selectedStoreId} onClick={onWarehouses}>读取仓库</button>
        <button className="primary" disabled={busy || !warehouseId || !stockReady.length} onClick={() => onStock(stockReady)}>设置库存并上架 · {stockReady.length} 件</button>
      </div>
      <small className="hint">库存设为 0 可暂停销售；需要隐藏商品卡片时使用归档。Ozon 显示状态以商品可见性和审核结果为准。</small>
    </section>
    <section className="panel results">
      <div className="panel-heading"><div><b>Ozon 商品池</b><small>{pool.length} 件商品 · 编辑完成后提交并管理生命周期</small></div><span className="tag">本地草稿</span></div>
      {!pool.length ? <div className="empty"><span>✦</span><b>商品池还是空的</b><small>从采集结果加入商品开始整理</small></div> :
        <div className="pool-grid">{pool.map(p => <article className="pool-card" key={p.product_id}>
          <div className="pool-image">{p.image_url && <img src={p.image_url} alt="" />}</div>
          <div className="pool-body">
            <span className="status-pill">{p.ozon_status || "待编辑"}</span><h3>{p.title}</h3>
            <p>{p.description || "尚未填写 Ozon 商品详情"}</p>
            <div className="pool-meta">{p.price || "未定价"} · 来源 ID {p.product_id}{p.ozon_product_id ? ` · Ozon ID ${p.ozon_product_id}` : ""}{p.ozon_import_status ? ` · ${p.ozon_import_status}` : ""}</div>
            <div className="pool-actions">
              <button className="secondary" onClick={() => onEdit(p)}>编辑商品</button>
              {!p.ozon_product_id && <button className="secondary" onClick={() => onMark(p.product_id)}>{p.ozon_status === "待上架" ? "取消待上架" : "标记待上架"}</button>}
              {p.ozon_product_id && p.ozon_store_id === selectedStoreId && p.ozon_status !== "已归档" && <button className="secondary" disabled={busy} onClick={() => onArchive([p], true)}>归档下架</button>}
              {p.ozon_product_id && p.ozon_store_id === selectedStoreId && p.ozon_status === "已归档" && <button className="secondary" disabled={busy} onClick={() => onArchive([p], false)}>恢复商品</button>}
              <button className="copy-link" onClick={() => onRemove(p.product_id)}>移出商品池</button>
            </div>
          </div>
        </article>)}</div>}
    </section>
    <section className="panel results">
      <div className="panel-heading"><div><b>Ozon 官方聊天消息</b><small>每 30 秒拉取一次，仅显示最近 50 个聊天中各 30 条消息</small></div><span className="tag">未读 {unread}</span></div>
      <div className="actions"><button className="secondary" disabled={busy || !selectedStoreId} onClick={onMessages}>立即接收消息</button></div>
      {!chats.length ? <div className="empty"><span>✉</span><b>暂无聊天消息</b><small>选择已连接的店铺后拉取 Ozon 聊天</small></div> :
        <div className="chat-list">{chats.map(chat => <article className="chat-card" key={chat.chat_id}><b>聊天 {chat.chat_id}</b><small>{chat.status} · {chat.type} · 未读 {chat.unread_count}</small>{chat.messages.slice(0, 3).map(message => <p key={message.message_id}><strong>{message.user.type || "User"}：</strong>{message.data.join("\n") || (message.is_image ? "[图片消息]" : "[空消息]")}</p>)}</article>)}</div>}
    </section>
  </>;
}

function EditProduct({ item, onChange, onSave, onClose, onImage }: { item: Product; onChange: (p: Product) => void; onSave: (p: Product) => void; onClose: () => void; onImage: (f: File) => void }) {
  const set = (key: keyof Product, value: string) => onChange({ ...item, [key]: value });
  return <div className="modal-backdrop"><section className="edit-modal"><div className="panel-heading"><div><b>编辑 Ozon 商品</b><small>商品池草稿 · 属性 JSON 按 Ozon 类目属性结构填写</small></div><button className="copy-link" onClick={onClose}>关闭 ×</button></div><div className="edit-layout"><div><div className="edit-preview">{item.image_url && <img src={item.image_url} alt="商品主图" />}</div><label className="secondary upload-btn">上传/替换图片<input type="file" accept="image/*" onChange={e => e.target.files?.[0] && onImage(e.target.files[0])} /></label><small className="hint">Ozon 需要公开 JPG/PNG 图片链接。当前本地图片上传只用于预览，不能直接作为 Ozon 图片；请将处理后的图片上传到公开图床，再填写可访问链接。</small><label className="field-title">公开主图链接<input value={item.image_url || ""} onChange={e => set("image_url", e.target.value)} placeholder="https://.../image.jpg" /></label><label className="field-title">附图链接（每行一个）<textarea rows={3} value={(item.images || []).join("\n")} onChange={e => onChange({...item,images:e.target.value.split(/\r?\n/)})} placeholder="https://.../image-2.jpg" /></label></div><div><label className="field-title">Ozon 商品标题</label><input value={item.title} onChange={e => set("title", e.target.value)} /><label className="field-title">售价（RUB）</label><input value={item.price || ""} onChange={e => set("price", e.target.value)} placeholder="例如 1290" /><label className="field-title">商品详情</label><textarea rows={4} value={item.description || ""} onChange={e => set("description", e.target.value)} placeholder="商品描述" /><div className="ozon-fields"><label>类目 ID<input type="number" value={item.description_category_id || ""} onChange={e => onChange({...item,description_category_id:Number(e.target.value)||undefined})} /></label><label>类型 ID<input type="number" value={item.type_id || ""} onChange={e => onChange({...item,type_id:Number(e.target.value)||undefined})} /></label><label>VAT<input value={item.vat || ""} onChange={e => set("vat",e.target.value)} placeholder="0 / 0.1 / 0.2" /></label><label>条码<input value={item.barcode || ""} onChange={e => set("barcode",e.target.value)} /></label><label>划线价（选填，需高于售价）<input value={item.old_price || ""} onChange={e => set("old_price",e.target.value)} placeholder="留空则不传" /></label></div><div className="ozon-fields">{(["depth","width","height","weight"] as const).map(k=><label key={k}>{({depth:"包装深度 mm",width:"包装宽度 mm",height:"包装高度 mm",weight:"包装重量 g"})[k]}<input type="number" value={item[k] || ""} onChange={e => onChange({...item,[k]:Number(e.target.value)||undefined})} /></label>)}</div><label className="field-title">Ozon 属性 JSON（按类目必填属性）</label><textarea rows={5} value={JSON.stringify(item.ozon_attributes || [],null,2)} onChange={e=>{try { const v=JSON.parse(e.target.value); if(Array.isArray(v)) onChange({...item,ozon_attributes:v}); } catch { /* keep last valid structure */ }}} placeholder={'[{"id":9048,"complex_id":0,"values":[{"value":"品牌/货号"}]}]'} /></div></div><div className="actions"><button className="primary" onClick={() => onSave({ ...item, ozon_status: "待上架" })}>保存并标记待上架</button><button className="secondary" onClick={onClose}>取消</button></div></section></div>;
}
createRoot(document.getElementById("root")!).render(<App />);
