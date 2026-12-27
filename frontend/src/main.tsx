/**
 * SentrixDQ Frontend Entrypoint
 * @author Bijjam Rakesh Reddy
 * @contributors Bijjam Rakesh Reddy, Gokulakrishnan
 * @poweredBy Info Services (https://www.infoservices.com/)
 */
import { createRoot } from "react-dom/client";
import App from "./App.tsx";
import "./index.css";

createRoot(document.getElementById("root")!).render(<App />);
