
import {
  LayoutDashboard,
  Users,
  BookOpen
} from "lucide-react";
import logo from "../assets/crea10-logo.png";

const menuItems = [
  { name: "Dashboard", icon: LayoutDashboard },
  { name: "Creator Directory", icon: Users },
];

export default function Topbar({ activePage, onNavigate }) {
  return (
    <header className="w-full bg-white border-b border-gray-200 flex items-center px-6 py-3 gap-8 shrink-0">
      {/* Logo */}
      <img src={logo} alt="Crea10" className="h-10 w-auto object-contain shrink-0" />

      {/* Main Navigation */}
      <nav className="flex items-center gap-1 flex-1">
        {menuItems.map((item) => {
          const Icon = item.icon;
          const active = activePage === item.name;

          return (
            <button
              key={item.name}
              onClick={() => onNavigate(item.name)}
              className={`flex items-center gap-2 px-3 py-2 rounded-lg text-sm transition ${
                active
                  ? "bg-indigo-50 text-indigo-700 font-semibold"
                  : "text-gray-600 hover:bg-gray-50"
              }`}
            >
              <Icon size={18} />
              {item.name}
            </button>
          );
        })}
      </nav>

      {/* Help */}
      <button
        onClick={() => onNavigate("Help & Documentation")}
        className={`flex items-center gap-2 px-3 py-2 rounded-lg text-sm transition shrink-0 ${
          activePage === "Help & Documentation"
            ? "bg-indigo-50 text-indigo-700 font-semibold"
            : "text-gray-600 hover:bg-gray-50"
        }`}
      >
        <BookOpen size={18} />
        Help & Documentation
      </button>
    </header>
  );
}
