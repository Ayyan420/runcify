import { ArrowRight, Bell, BookOpen, CornerDownLeft, FolderGit2, LayoutGrid, LifeBuoy, LogIn, LogOut, Moon, Plus, Search, Settings, Sun } from "lucide-react";
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import { projects as projectsApi } from "../api/endpoints";
import { clearTokens, isAuthenticated } from "../api/client";
import type { Project } from "../api/types";
import { useTheme } from "../context/ThemeContext";

type Item = { id: string; label: string; hint: string; icon: ReactNode; run: () => void };

/** Ctrl/Cmd+K (or "/") opens a quick-jump box: pages, your projects and actions. Arrow keys and Enter, Esc to close. */
export function CommandPalette() {
  const navigate = useNavigate();
  const { theme, setTheme } = useTheme();
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [cursor, setCursor] = useState(0);
  const [projects, setProjects] = useState<Project[]>([]);
  const input = useRef<HTMLInputElement>(null);
  const authed = isAuthenticated();

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const typing = /^(INPUT|TEXTAREA|SELECT)$/.test((e.target as HTMLElement)?.tagName) || (e.target as HTMLElement)?.isContentEditable;
      if ((e.key === "k" && (e.metaKey || e.ctrlKey)) || (e.key === "/" && !typing)) {
        e.preventDefault();
        setOpen((v) => !v);
      } else if (e.key === "Escape") setOpen(false);
    };
    const onOpen = () => setOpen(true);
    window.addEventListener("keydown", onKey);
    window.addEventListener("open-palette", onOpen);
    return () => {
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("open-palette", onOpen);
    };
  }, []);

  useEffect(() => {
    if (!open) return;
    setQuery("");
    setCursor(0);
    setTimeout(() => input.current?.focus(), 30);
    if (authed) projectsApi.list().then((r) => setProjects(r.results)).catch(() => {});
  }, [open, authed]);

  const items = useMemo<Item[]>(() => {
    const go = (path: string) => () => navigate(path);
    const base: Item[] = authed
      ? [
          { id: "p", label: "Projects", hint: "Page", icon: <LayoutGrid size={16} />, run: go("/dashboard") },
          { id: "n", label: "Deploy a new project", hint: "Action", icon: <Plus size={16} />, run: go("/projects/new") },
          { id: "b", label: "Billing", hint: "Page", icon: <Settings size={16} />, run: go("/billing") },
          { id: "inv", label: "Invoices and receipts", hint: "Page", icon: <Settings size={16} />, run: go("/invoices") },
          { id: "i", label: "Inbox, all notifications", hint: "Page", icon: <Bell size={16} />, run: go("/inbox") },
          { id: "s", label: "Support tickets", hint: "Page", icon: <LifeBuoy size={16} />, run: go("/support") },
          { id: "h", label: "Help and guides", hint: "Page", icon: <BookOpen size={16} />, run: go("/help") },
          { id: "st", label: "Settings, billing and security", hint: "Page", icon: <Settings size={16} />, run: go("/settings") },
          ...projects.map((p) => ({ id: p.id, label: p.name, hint: `${p.stack}${p.stack_version ? ` ${p.stack_version}` : ""}`, icon: <FolderGit2 size={16} />, run: go(`/projects/${p.id}`) })),
        ]
      : [
          { id: "home", label: "Home", hint: "Page", icon: <LayoutGrid size={16} />, run: go("/") },
          { id: "login", label: "Log in", hint: "Page", icon: <LogIn size={16} />, run: go("/login") },
          { id: "signup", label: "Start free trial", hint: "Page", icon: <Plus size={16} />, run: go("/signup") },
          { id: "help", label: "Help and guides", hint: "Page", icon: <BookOpen size={16} />, run: go("/help") },
        ];
    const dark = document.documentElement.getAttribute("data-theme") === "dark" || (theme === "system" && window.matchMedia?.("(prefers-color-scheme: dark)").matches);
    base.push({ id: "theme", label: dark ? "Switch to light mode" : "Switch to dark mode", hint: "Action", icon: dark ? <Sun size={16} /> : <Moon size={16} />, run: () => setTheme(dark ? "light" : "dark") });
    if (authed) base.push({ id: "out", label: "Log out", hint: "Action", icon: <LogOut size={16} />, run: () => { clearTokens(); navigate("/login"); } });
    return base;
  }, [authed, projects, navigate, theme, setTheme]);

  const shown = useMemo(() => {
    const words = query.toLowerCase().split(/\s+/).filter(Boolean);
    return items.filter((i) => words.every((w) => `${i.label} ${i.hint}`.toLowerCase().includes(w)));
  }, [items, query]);

  useEffect(() => setCursor(0), [query]);
  if (!open) return null;

  const choose = (i?: Item) => {
    if (!i) return;
    setOpen(false);
    i.run();
  };

  return (
    <div className="palette-backdrop" onMouseDown={() => setOpen(false)}>
      <div className="palette" role="dialog" aria-modal="true" aria-label="Quick jump" onMouseDown={(e) => e.stopPropagation()}>
        <div className="palette-input">
          <Search size={17} />
          <input
            ref={input}
            value={query}
            placeholder="Jump to a page, a project or an action…"
            aria-label="Search"
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "ArrowDown") { e.preventDefault(); setCursor((c) => Math.min(c + 1, shown.length - 1)); }
              else if (e.key === "ArrowUp") { e.preventDefault(); setCursor((c) => Math.max(c - 1, 0)); }
              else if (e.key === "Enter") { e.preventDefault(); choose(shown[cursor]); }
            }}
          />
          <kbd>Esc</kbd>
        </div>
        <ul className="palette-list" role="listbox">
          {shown.length === 0 && <li className="palette-empty">Nothing matches “{query}”.</li>}
          {shown.map((i, idx) => (
            <li key={i.id} role="option" aria-selected={idx === cursor} className={idx === cursor ? "active" : ""} onMouseEnter={() => setCursor(idx)} onClick={() => choose(i)}>
              <span className="palette-icon">{i.icon}</span>
              <span className="palette-label">{i.label}</span>
              <span className="palette-hint">{i.hint}</span>
              {idx === cursor ? <CornerDownLeft size={14} /> : <ArrowRight size={14} className="palette-arrow" />}
            </li>
          ))}
        </ul>
        <div className="palette-foot"><span><kbd>↑</kbd><kbd>↓</kbd> move</span><span><kbd>Enter</kbd> open</span><span><kbd>Ctrl</kbd><kbd>K</kbd> toggle</span></div>
      </div>
    </div>
  );
}
