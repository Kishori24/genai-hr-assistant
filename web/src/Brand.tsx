import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { Check, Eye, EyeOff, Moon, Sun, Gem } from "lucide-react";
const modes = [
  {
    id: "signature",
    name: "Signature",
    icon: Gem,
    base: "#102642",
    accent: "#62e2b5",
  },
  { id: "light", name: "Light", icon: Sun, base: "#f9f6ec", accent: "#06765a" },
  { id: "dark", name: "Dark", icon: Moon, base: "#181f2d", accent: "#94cbb6" },
] as const;
const read = () => document.documentElement.dataset.theme || "signature";
function apply(id: string) {
  const mode = modes.find((m) => m.id === id) || modes[0];
  document.documentElement.dataset.theme = mode.id;
  document
    .querySelector('meta[name="theme-color"]')
    ?.setAttribute("content", mode.base);
  window.dispatchEvent(new Event("veymant-theme"));
}
apply(read());
window.addEventListener("storage", (e) => {
  if (e.key === "veymant.theme") apply(e.newValue || "signature");
});
function subscribe(fn: () => void) {
  window.addEventListener("veymant-theme", fn);
  return () => window.removeEventListener("veymant-theme", fn);
}
export function useTheme() {
  return useSyncExternalStore(subscribe, read);
}
export function ThemePicker({ expanded = false }: { expanded?: boolean }) {
  const theme = useTheme(),
    [open, setOpen] = useState(false),
    root = useRef<HTMLDivElement>(null),
    trigger = useRef<HTMLButtonElement>(null);
  const Icon = modes.find((m) => m.id === theme)?.icon || Gem;
  useEffect(() => {
    if (!open) return;
    function outside(e: PointerEvent) {
      if (!root.current?.contains(e.target as Node)) setOpen(false);
    }
    document.addEventListener("pointerdown", outside);
    return () => document.removeEventListener("pointerdown", outside);
  }, [open]);
  return (
    <div
      ref={root}
      className={"themePicker" + (expanded ? " expanded" : "")}
      onBlur={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget)) setOpen(false);
      }}
      onKeyDown={(e) => {
        if (e.key === "Escape") {
          setOpen(false);
          trigger.current?.focus();
        }
      }}
    >
      {!expanded && (
        <button
          ref={trigger}
          type="button"
          className="themeTrigger"
          title="Appearance"
          aria-label="Choose theme"
          aria-expanded={open}
          onClick={() => setOpen(!open)}
        >
          <Icon size={18} />
        </button>
      )}
      {(expanded || open) && (
        <div className="themeChoices" role="group" aria-label="Appearance">
          <strong>Appearance</strong>
          {modes.map(({ id, name, icon: Symbol, base, accent }) => (
            <button
              type="button"
              key={id}
              aria-pressed={theme === id}
              onClick={() => {
                apply(id);
                try {
                  localStorage.setItem("veymant.theme", id);
                } catch {}
                setOpen(false);
                trigger.current?.focus();
              }}
            >
              <i style={{ background: base, color: accent }}>
                <Symbol size={16} />
              </i>
              {name}
              {theme === id && <Check size={15} />}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
export function Password({ registration }: { registration: boolean }) {
  const [visible, toggle] = useState(false);
  return (
    <div className="passField">
      <label htmlFor="login-password">PASSWORD</label>
      <input
        id="login-password"
        name="password"
        required
        minLength={8}
        placeholder="At least 8 characters"
        autoComplete={registration ? "new-password" : "current-password"}
        type={visible ? "text" : "password"}
      />
      <button
        type="button"
        aria-label={visible ? "Hide password" : "Show password"}
        onClick={() => toggle(!visible)}
      >
        {visible ? <EyeOff size={18} /> : <Eye size={18} />}
      </button>
    </div>
  );
}
export function Loading() {
  return (
    <div className="vLoading" role="status">
      <img src="/favicon.svg" alt="" width="40" />
      Loading Veymant…
    </div>
  );
}
