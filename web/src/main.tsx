import { render } from "preact";
import { App } from "./App";
import { isAppPath, lockAppGestures } from "./lib/appShell";
import "./styles.css";

if (isAppPath(window.location.pathname)) lockAppGestures();

render(<App />, document.getElementById("app")!);
