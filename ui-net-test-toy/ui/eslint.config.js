import { defineConfig } from "eslint/config";
import { e2e, ignores, reactApp } from "./kast-config/eslint.js";

export default defineConfig([ignores(), reactApp(), e2e()]);
