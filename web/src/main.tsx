import { render } from "preact";
import { App } from "./App";
import { isAppPath, lockAppGestures } from "./lib/appShell";
import { installAuthBridge } from "./lib/auth";
import "./styles.css";

if (isAppPath(window.location.pathname)) {
  lockAppGestures();
  // before the first render, so the app can refresh the access token at any time
  installAuthBridge();
}

render(<App />, document.getElementById("app")!);
