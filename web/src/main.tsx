// Entry point: fonts, styles and the page routes.
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Route, Routes } from "react-router-dom";
import "@fontsource-variable/geist";
import "@fontsource-variable/geist-mono";
import "./index.css";
import { Shell } from "./components/Shell";
import { Overview } from "./pages/Overview";
import { Queue } from "./pages/Queue";
import { CasePage } from "./pages/Case";
import { Rings } from "./pages/Rings";
import { Accounts } from "./pages/Accounts";
import { AccountPage } from "./pages/Account";
import { Evaluation } from "./pages/Evaluation";
import { NotFound } from "./pages/NotFound";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <BrowserRouter>
      <Routes>
        <Route element={<Shell />}>
          <Route index element={<Overview />} />
          <Route path="cases" element={<Queue />} />
          <Route path="cases/:caseId" element={<CasePage />} />
          <Route path="rings" element={<Rings />} />
          <Route path="accounts" element={<Accounts />} />
          <Route path="accounts/:accountId" element={<AccountPage />} />
          <Route path="evaluation" element={<Evaluation />} />
          <Route path="*" element={<NotFound />} />
        </Route>
      </Routes>
    </BrowserRouter>
  </StrictMode>,
);
