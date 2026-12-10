import { Search, ShieldBan, Globe, Clock } from "lucide-react";

const LANGUAGES = [
  "All",
  "Hindi",
  "Tamil",
  "Gujarati",
  "Marathi",
  "Telugu",
  "Kannada",
  "Malayalam",
  "Bengali",
  "Odia",
  "Assamese",
];

export default function RetailerSidebar({
  retailers,
  selectedId,
  onSelect,
  search,
  onSearchChange,
  languageFilter,
  onLanguageChange,
}) {
  return (
    <aside className="flex flex-col h-full bg-slate-900/80 border border-slate-800 rounded-xl overflow-hidden">
      <div className="p-3 border-b border-slate-800 space-y-2">
        <div className="flex items-center justify-between">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
            GT Retailers ({retailers.length})
          </h2>
          <span className="text-[11px] text-slate-500">10 Languages</span>
        </div>

        <div className="relative">
          <Search className="w-3.5 h-3.5 text-slate-500 absolute left-2.5 top-2.5" />
          <input
            type="text"
            value={search}
            onChange={(e) => onSearchChange(e.target.value)}
            placeholder="Search R002, store, city..."
            className="w-full pl-8 pr-3 py-1.5 text-xs bg-slate-950 border border-slate-800 rounded-lg text-slate-100 placeholder-slate-500 focus:outline-none focus:border-marico-teal"
          />
        </div>

        <select
          value={languageFilter}
          onChange={(e) => onLanguageChange(e.target.value)}
          className="w-full px-2.5 py-1.5 text-xs bg-slate-950 border border-slate-800 rounded-lg text-slate-200 focus:outline-none focus:border-marico-teal"
        >
          {LANGUAGES.map((lang) => (
            <option key={lang} value={lang}>
              {lang === "All" ? "All 10 Languages" : lang}
            </option>
          ))}
        </select>
      </div>

      <div className="flex-1 overflow-y-auto divide-y divide-slate-800/60">
        {retailers.map((r) => {
          const isSelected = r.retailer_id === selectedId;
          return (
            <button
              key={r.retailer_id}
              onClick={() => onSelect(r.retailer_id)}
              className={`w-full text-left px-3 py-2.5 transition-colors ${
                isSelected
                  ? "bg-marico-blue/25 border-l-2 border-marico-teal"
                  : "hover:bg-slate-800/50"
              }`}
            >
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs font-semibold text-white truncate">
                  {r.retailer_id} · {r.retailer_name}
                </span>
                {r.do_not_call_flag ? (
                  <span className="inline-flex items-center gap-1 px-1.5 py-0.5 text-[10px] font-medium rounded bg-rose-500/20 text-rose-300 border border-rose-500/30">
                    <ShieldBan className="w-2.5 h-2.5" /> DNC
                  </span>
                ) : (
                  <span className="text-[10px] px-1.5 py-0.5 rounded bg-slate-800 text-slate-300">
                    {r.distributor_id}
                  </span>
                )}
              </div>
              <div className="mt-1 flex items-center justify-between text-[11px] text-slate-400">
                <span>
                  {r.city}, {r.state}
                </span>
                <span className="text-marico-teal font-medium">{r.retailer_segment}</span>
              </div>
              <div className="mt-1 flex items-center gap-3 text-[10px] text-slate-500">
                <span className="inline-flex items-center gap-1">
                  <Globe className="w-2.5 h-2.5" /> {r.preferred_language}
                </span>
                <span className="inline-flex items-center gap-1">
                  <Clock className="w-2.5 h-2.5" /> {r.preferred_calling_window}
                </span>
              </div>
            </button>
          );
        })}
      </div>
    </aside>
  );
}
