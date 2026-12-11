
import { useState } from "react";

import Topbar from "./components/Topbar";
import Dashboard from "./pages/Dashboard";
import CreatorDirectory from "./pages/CreatorDirectory";
import HelpDocumentation from "./pages/HelpDocumentation";

function App() {
  const [activePage, setActivePage] = useState("Dashboard");

  const renderPage = () => {
    switch (activePage) {
      case "Dashboard":
        return <Dashboard />;

      case "Creator Directory":
        return <CreatorDirectory />;

      case "Help & Documentation":
        return <HelpDocumentation />;

      default:
        return (
          <div className="p-8">
            <h1 className="text-2xl font-bold">{activePage}</h1>
            <p className="text-gray-500 mt-2">
              This module is coming soon.
            </p>
          </div>
        );
    }
  };

  return (
    <div className="flex flex-col min-h-screen bg-gray-50">
      <Topbar
        activePage={activePage}
        onNavigate={setActivePage}
      />

      <main className="flex-1 min-w-0">
        {renderPage()}
      </main>
    </div>
  );
}

export default App;
