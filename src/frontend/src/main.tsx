import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import { ReviewToastProvider } from "./components/ui/ReviewToast";
import "./styles/tokens.css";
import "./styles/globals.css";
import "./styles/design.css";
import "./styles/chat.css";
import "./styles/library.css";
import "./styles/versions.css";
import "./styles/guide.css";

const root = document.getElementById("root");

if (!root) {
  throw new Error("앱 루트를 찾을 수 없습니다.");
}

createRoot(root).render(
  <StrictMode>
    <ReviewToastProvider><App /></ReviewToastProvider>
  </StrictMode>,
);
