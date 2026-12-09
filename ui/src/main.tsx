import ReactDOM from "react-dom/client";
import App from "./App";
import "./index.css";
import { initializeTheme } from "./_common/utils/themeManager";

// Initialize theme immediately to prevent flash of unstyled content
initializeTheme();

const rootElement = document.getElementById("root");
if (!rootElement) {
  throw new Error("Root element #root not found");
}
ReactDOM.createRoot(rootElement).render(<App />);
