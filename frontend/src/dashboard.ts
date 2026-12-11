import { mount } from "svelte";
import "./app.css";
import Dashboard from "./dashboard/Dashboard.svelte";

mount(Dashboard, { target: document.getElementById("app")! });
