import React, { createContext, useContext, useState, useCallback, useMemo } from 'react';
import { toast } from 'sonner';

export type CopilotIntent = 'RCA' | 'IMPACT_ANALYSIS' | 'OWNERSHIP_LOOKUP' | 'GOVERNANCE_ADVICE' | 'SLA_ANALYSIS' | 'GENERAL_QUERY';

export interface RecommendedAction {
  title: string;
  description: string;
  action_type: string;
  payload?: any;
}

export interface CopilotResponse {
  summary: string;
  root_cause?: string;
  impact?: string;
  recommended_actions: RecommendedAction[];
  confidence: number;
  intent_detected: CopilotIntent;
  data_sources: string[];
}

export interface Message {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  response?: CopilotResponse;
  timestamp: Date;
}

interface AICopilotContextType {
  messages: Message[];
  isLoading: boolean;
  isOpen: boolean;
  setIsOpen: (open: boolean) => void;
  sendMessage: (query: string, contextId?: string, contextType?: string) => Promise<void>;
  sendFeedback: (messageId: string, rating: 'good' | 'bad', comment?: string) => Promise<void>;
  clearHistory: () => void;
}

const AICopilotContext = createContext<AICopilotContextType | undefined>(undefined);

export const AICopilotProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [messages, setMessages] = useState<Message[]>([]);
  const [isLoading, setIsLoading] = useState(false);
  const [isOpen, setIsOpen] = useState(false);

  const sendMessage = useCallback(async (query: string, contextId?: string, contextType: string = 'global') => {
    const userMessage: Message = {
      id: Math.random().toString(36).substring(7),
      role: 'user',
      content: query,
      timestamp: new Date(),
    };

    setMessages((prev) => [...prev, userMessage]);
    setIsLoading(true);

    try {
      const response = await fetch('/api/ai/copilot/query', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'Authorization': `Bearer ${localStorage.getItem('token')}`, // Assuming token is in localStorage
        },
        body: JSON.stringify({
          query,
          context_id: contextId,
          context_type: contextType,
          history: messages.map(m => ({ role: m.role, content: m.content })).slice(-5),
        }),
      });

      if (!response.ok) {
        throw new Error('Failed to fetch copilot response');
      }

      const data: CopilotResponse = await response.json();

      const assistantMessage: Message = {
        id: Math.random().toString(36).substring(7),
        role: 'assistant',
        content: data.summary,
        response: data,
        timestamp: new Date(),
      };

      setMessages((prev) => [...prev, assistantMessage]);
    } catch (error) {
      console.error('Copilot Error:', error);
      toast.error('Copilot is currently unavailable. Please try again.');
    } finally {
      setIsLoading(false);
    }
  }, [messages]);

  const sendFeedback = useCallback(async (messageId: string, rating: 'good' | 'bad', comment?: string) => {
    const message = messages.find(m => m.id === messageId);
    if (!message || !message.response) return;

    try {
      await fetch('/api/ai/copilot/feedback', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'Authorization': `Bearer ${localStorage.getItem('token')}`,
        },
        body: JSON.stringify({
          query: message.content,
          summary: message.response.summary,
          rating,
          comment,
          context_id: message.response.context_used?.entity_id,
          context_type: message.response.context_used?.entity_type,
        }),
      });
      toast.success('Thank you for your feedback!');
    } catch (error) {
      console.error('Feedback Error:', error);
    }
  }, [messages]);

  const clearHistory = useCallback(() => setMessages([]), []);

  const value = useMemo(
    () => ({ messages, isLoading, isOpen, setIsOpen, sendMessage, sendFeedback, clearHistory }),
    [messages, isLoading, isOpen, sendMessage, sendFeedback, clearHistory],
  );

  return (
    <AICopilotContext.Provider value={value}>
      {children}
    </AICopilotContext.Provider>
  );
};

export const useAICopilot = () => {
  const context = useContext(AICopilotContext);
  if (!context) {
    throw new Error('useAICopilot must be used within an AICopilotProvider');
  }
  return context;
};
