import { useOutletContext } from "react-router-dom";
import type { AppCtx } from "./Layout";

export const useAppCtx = () => useOutletContext<AppCtx>();
