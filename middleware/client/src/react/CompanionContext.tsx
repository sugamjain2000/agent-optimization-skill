/**
 * React Context Provider for @gecx/companion-kit
 */

import React, { createContext, useContext, useEffect, useState, useMemo } from 'react';
import { HeadlessCompanionClient } from '../core/client.js';
import { CompanionClientState, ClientTransportConfig } from '../core/types.js';

export interface CompanionContextValue {
  client: HeadlessCompanionClient;
  state: CompanionClientState;
}

const CompanionContext = createContext<CompanionContextValue | null>(null);

export interface CompanionProviderProps {
  client?: HeadlessCompanionClient;
  config?: ClientTransportConfig;
  autoConnect?: boolean;
  children: React.ReactNode;
}

export const CompanionProvider: React.FC<CompanionProviderProps> = ({
  client: providedClient,
  config,
  autoConnect = true,
  children,
}) => {
  const client = useMemo(() => {
    if (providedClient) return providedClient;
    if (!config) {
      throw new Error('[CompanionProvider] Must provide either a client instance or config object');
    }
    return new HeadlessCompanionClient(config);
  }, [providedClient, config]);

  const [state, setState] = useState<CompanionClientState>(client.state);

  useEffect(() => {
    const unsubscribe = client.subscribe((newState) => {
      setState(newState);
    });

    if (autoConnect) {
      client.connect().catch((err) => {
        console.error('[CompanionProvider] Failed auto-connecting to stream:', err);
      });
    }

    return () => {
      unsubscribe();
      if (autoConnect) {
        client.disconnect();
      }
    };
  }, [client, autoConnect]);

  const value = useMemo(() => ({ client, state }), [client, state]);

  return (
    <CompanionContext.Provider value={value}>
      {children}
    </CompanionContext.Provider>
  );
};

export function useCompanionContext(): CompanionContextValue {
  const ctx = useContext(CompanionContext);
  if (!ctx) {
    throw new Error('useCompanionContext must be used within a <CompanionProvider>');
  }
  return ctx;
}
