import { createContext } from "react";
import type { AppConfig } from "../services/configService";

export interface ContainerManager {
  id: string;
  name: string;
  url: string;
}

export interface ConfigContextType {
  config: AppConfig | null;
  loading: boolean;
  error: string | null;
  refetch: () => Promise<void>;

  // Container Manager management
  containerManagers: ContainerManager[];
  selectedContainerManagerId: string | null;
  selectedContainerManager: ContainerManager | null;
  addContainerManager: (name: string, url: string) => Promise<boolean>;
  updateContainerManager: (id: string, name: string, url: string) => Promise<boolean>;
  removeContainerManager: (id: string) => void;
  selectContainerManager: (id: string) => void;
}

export const ConfigContext = createContext<ConfigContextType | undefined>(undefined);
