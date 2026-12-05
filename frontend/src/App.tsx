import { lazy, Suspense } from "react";
import { Navigate, Route, Routes } from "react-router-dom";

import { AppShell } from "./components/AppShell";
import { LibraryPage } from "./pages/LibraryPage";

const PaperPage = lazy(() =>
  import("./pages/PaperPage").then((module) => ({ default: module.PaperPage })),
);

const ModelApiSettingsPage = lazy(() =>
  import("./pages/ModelApiSettingsPage").then((module) => ({
    default: module.ModelApiSettingsPage,
  })),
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
          path="/settings/model-api"
          element={
            <Suspense fallback={<div className="route-loading">正在打开设置</div>}>
              <ModelApiSettingsPage />
            </Suspense>
          }
        />
        <Route path="*" element={<Navigate replace to="/" />} />
      </Routes>
    </AppShell>
  );
}
