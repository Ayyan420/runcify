import { Download } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { billing } from "../api/endpoints";
import { ApiError, downloadFile } from "../api/client";
import type { CustomInvoice, Invoice } from "../api/types";
import { useToast } from "../context/ToastContext";
import { EmptyState } from "../components/EmptyState";

type Row = { id: string; number: string; project: string; title: string; cents: number; status: string; date: string; custom: boolean; cur: string };
const money = (c: number, currency = "USD") => new Intl.NumberFormat(undefined, { style: "currency", currency, maximumFractionDigits: 2 }).format(c / 100);

/** Every invoice and receipt, for every project, with filters. Each one downloads as a PDF. */
export function InvoicesPage() {
  const toast = useToast();
  const [rows, setRows] = useState<Row[] | null>(null);
  const [status, setStatus] = useState("");
  const [range, setRange] = useState("");
  const [sort, setSort] = useState("new");
  const [card, setCard] = useState(false);
  const [paying, setPaying] = useState("");
  useEffect(() => {
    Promise.all([billing.listInvoices().catch(() => ({ results: [] as Invoice[] })), billing.listCustomInvoices().catch(() => ({ results: [] as CustomInvoice[] }))]).then(([a, b]) => {
      const inv: Row[] = a.results.map((i: Invoice) => ({ id: i.id, number: i.number, project: i.project_name, title: "Subscription", cents: i.amount_cents, status: i.status, date: i.created_at, custom: false, cur: b.results[0]?.currency ?? "USD" }));
      const cus: Row[] = b.results.map((i: CustomInvoice) => ({ id: i.id, number: i.number, project: "", title: i.title, cents: i.amount_cents, status: i.status, date: i.created_at, custom: true, cur: i.currency }));
      setCard(!!(b as { card_available?: boolean }).card_available);
      setRows([...inv, ...cus]);
    });
    const result = new URLSearchParams(window.location.search).get("checkout"); // back from the card payment page
    if (result) {
      toast(result === "success" ? "Payment received. It can take a moment to show up here." : "The payment was cancelled. Nothing was charged.", result === "success" ? "success" : "error");
      window.history.replaceState({}, "", window.location.pathname);
    }
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const pay = (r: Row) => {
    setPaying(r.id);
    billing.payCustomInvoice(r.id).then((x) => window.location.assign(x.checkout_url)).catch((e) => { setPaying(""); toast(e instanceof ApiError ? e.message : "The card payment could not be started", "error"); });
  };
  const shown = useMemo(() => {
    const now = Date.now();
    const since = range === "month" ? new Date(new Date().getFullYear(), new Date().getMonth(), 1).getTime() : range === "30" ? now - 30 * 864e5 : range === "year" ? new Date(new Date().getFullYear(), 0, 1).getTime() : 0;
    const out = (rows ?? []).filter((r) => (!status || r.status === status) && new Date(r.date).getTime() >= since);
    out.sort((a, b) => sort === "old" ? +new Date(a.date) - +new Date(b.date) : sort === "high" ? b.cents - a.cents : sort === "low" ? a.cents - b.cents : +new Date(b.date) - +new Date(a.date));
    return out;
  }, [rows, status, range, sort]);
  const paid = shown.filter((r) => r.status === "paid").reduce((s, r) => s + r.cents, 0);
  const get = (r: Row, kind: "pdf" | "receipt") =>
    downloadFile(`/billing/${r.custom ? "custom-invoices" : "invoices"}/${r.id}/${kind}/`, `${kind}-${r.number}.pdf`).catch((e) => toast(e instanceof ApiError ? e.message : "Download failed", "error"));
  return (
    <div className="page">
      <h1>Invoices and receipts</h1>
      <p className="muted">All your invoices and payment receipts, for every project. Download each one as a PDF.</p>
      <div className="inbox-tools">
        <select className="input" aria-label="Status" value={status} onChange={(e) => setStatus(e.target.value)} style={{ maxWidth: 160 }}>
          <option value="">Any status</option><option value="paid">Paid</option><option value="pending">Pending</option><option value="failed">Failed</option><option value="void">Cancelled</option>
        </select>
        <select className="input" aria-label="Date" value={range} onChange={(e) => setRange(e.target.value)} style={{ maxWidth: 160 }}>
          <option value="">Any date</option><option value="month">This month</option><option value="30">Last 30 days</option><option value="year">This year</option>
        </select>
        <select className="input" aria-label="Sort" value={sort} onChange={(e) => setSort(e.target.value)} style={{ maxWidth: 200 }}>
          <option value="new">Newest first</option><option value="old">Oldest first</option><option value="high">Amount: high to low</option><option value="low">Amount: low to high</option>
        </select>
        <div className="card ops-kpi" style={{ padding: "8px 14px", marginLeft: "auto" }}><div className="stat-tile-label">Paid in this view</div><strong>{money(paid, shown[0]?.cur)}</strong></div>
      </div>
      {!rows && <p className="muted">Loading…</p>}
      {rows && shown.length === 0 && <EmptyState icon={Download} title="No invoices here" description={rows.length ? "Nothing matches these filters." : "Invoices appear after your first payment."} />}
      {shown.length > 0 && (
        <div className="card dash-table-wrap">
          <table className="dash-table">
            <thead><tr><th>Number</th><th>For</th><th>Date</th><th>Status</th><th className="num">Amount</th><th /></tr></thead>
            <tbody>
              {shown.map((r) => (
                <tr key={r.id}>
                  <td><code>{r.number}</code></td><td>{r.project || r.title}</td><td>{new Date(r.date).toLocaleDateString()}</td>
                  <td><span className={`pill pill-${r.status === "paid" ? "success" : r.status === "failed" ? "danger" : "warning"}`}>{r.status}</span></td>
                  <td className="num">{money(r.cents, r.cur)}</td>
                  <td style={{ whiteSpace: "nowrap" }}>
                    {card && r.custom && r.status === "pending" && <><button className="btn btn-sm" disabled={!!paying} onClick={() => pay(r)}>{paying === r.id ? "Opening…" : "Pay by card"}</button>{" "}</>}
                    <button className="btn btn-secondary btn-sm" onClick={() => get(r, "pdf")}><Download size={13} /> Invoice</button>{" "}
                    {r.status === "paid" && <button className="btn btn-ghost btn-sm" onClick={() => get(r, "receipt")}>Receipt</button>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
