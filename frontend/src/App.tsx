import { lazy, Suspense } from "react";
import { Navigate, Route, Routes } from "react-router-dom";

import { AppShell } from "./components/AppShell";
import { LibraryPage } from "./pages/LibraryPage";

const PaperPage = lazy(() =>
  import("./pages/PaperPage").then((module) => ({ default: module.PaperPage })),
);

const SettingsPage = lazy(() =>
  import("./pages/SettingsPage").then((module) => ({ default: module.SettingsPage })),
);

export function App() {
  return (
    <AppShell>
      <Routes>
        <Route path="/" element={<LibraryPage />} />
        <Route
          path="/papers/:id"
          element={
            <Suspense fallback={<div className="route-loading">正在打开论文</div>}>
              <PaperPage />
            </Suspense>
          }
        />
        <Route
          path="/settings"
          element={
            <Suspense fallback={<div className="route-loading">正在打开设置</div>}>
              <SettingsPage />
            </Suspense>
          }
        />
        <Route path="/settings/model-api" element={<Navigate replace to="/settings" />} />
        <Route path="*" element={<Navigate replace to="/" />} />
      </Routes>
    </AppShell>
  );
}
