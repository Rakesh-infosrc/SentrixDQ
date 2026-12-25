import React, { useState } from 'react';
import { Bot, Send, Sparkles, Brain, Shield, Info, ArrowRight, ThumbsUp, ThumbsDown } from 'lucide-react';
import { Sheet, SheetContent, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Badge } from "@/components/ui/badge";
import { useAICopilot } from '@/contexts/AICopilotContext';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';

export const AICopilotChat = () => {
  const { messages, isLoading, isOpen, setIsOpen, sendMessage, sendFeedback } = useAICopilot();
  const [input, setInput] = useState('');

  const handleSend = () => {
    if (!input.trim()) return;
    sendMessage(input);
    setInput('');
  };

  return (
    <Sheet open={isOpen} onOpenChange={setIsOpen}>
      <SheetContent 
        side="right" 
        className="w-[450px] sm:w-[540px] border-l border-white/10 bg-slate-950/95 backdrop-blur-xl p-0 flex flex-col"
      >
        <SheetHeader className="p-6 border-b border-white/10 bg-gradient-to-r from-indigo-600/10 to-purple-600/10 backdrop-blur-md">
          <div className="flex items-center gap-3">
            <div className="p-2 bg-indigo-600 rounded-lg shadow-lg shadow-indigo-500/20 ring-1 ring-white/10">
              <Sparkles className="w-5 h-5 text-white" />
            </div>
            <div>
              <SheetTitle className="text-white text-xl">Data Sentinel Copilot</SheetTitle>
              <p className="text-slate-400 text-xs">Enterprise Intelligence Assistant</p>
            </div>
          </div>
        </SheetHeader>

        <ScrollArea className="flex-1 p-6">
          <div className="space-y-6">
            {messages.length === 0 && (
              <div className="flex flex-col items-center justify-center h-[400px] text-center space-y-6">
                <div className="relative">
                  <Sparkles className="w-16 h-16 text-indigo-400/30 animate-pulse" />
                  <Bot className="w-8 h-8 text-indigo-400 absolute inset-0 m-auto" />
                </div>
                <div>
                  <h3 className="text-white font-medium text-lg">How can I help you?</h3>
                  <p className="text-slate-500 text-sm max-w-[280px] mt-2">
                    I can help you analyze incidents, identify business impact, and suggest resolutions.
                  </p>
                </div>
                <div className="grid grid-cols-1 gap-2 w-full max-w-sm px-4">
                  {[
                    "Why is this incident failing?",
                    "What is the impact on downstream apps?",
                    "Who is the owner for this table?",
                    "Check SLA compliance status"
                  ].map((q) => (
                    <Button 
                      key={q} 
                      variant="outline" 
                      className="justify-between text-xs border-white/5 bg-white/5 hover:bg-white/10 text-slate-300 group"
                      onClick={() => sendMessage(q)}
                    >
                      {q}
                      <ArrowRight className="w-3 h-3 opacity-0 group-hover:opacity-100 transition-opacity" />
                    </Button>
                  ))}
                </div>
              </div>
            )}
            
            {messages.map((m) => (
              <div key={m.id} className={`flex flex-col ${m.role === 'user' ? 'items-end' : 'items-start'} space-y-2`}>
                <div className={`max-w-[90%] rounded-2xl p-4 ${
                  m.role === 'user' 
                  ? 'bg-indigo-600 text-white rounded-tr-none shadow-lg shadow-indigo-500/10' 
                  : 'bg-white/5 border border-white/10 text-slate-200 rounded-tl-none'
                }`}>
                  {m.role === 'assistant' && m.response ? (
                    <div className="space-y-4">
                      <div className="prose prose-invert prose-sm max-w-none text-slate-200 leading-relaxed">
                        <ReactMarkdown remarkPlugins={[remarkGfm]}>{m.content}</ReactMarkdown>
                      </div>

                      {m.response.root_cause && (
                        <div className="p-3 bg-red-500/10 border border-red-500/20 rounded-xl">
                          <div className="flex items-center gap-2 text-red-400 text-[10px] font-bold mb-2 uppercase tracking-widest">
                            <Brain className="w-3 h-3" /> Root Cause Analysis
                          </div>
                          <div className="prose prose-invert prose-xs text-red-100/90 leading-normal">
                            <ReactMarkdown>{m.response.root_cause}</ReactMarkdown>
                          </div>
                        </div>
                      )}

                      {m.response.impact && (
                        <div className="p-3 bg-amber-500/10 border border-amber-500/20 rounded-xl">
                          <div className="flex items-center gap-2 text-amber-400 text-[10px] font-bold mb-2 uppercase tracking-widest">
                            <Shield className="w-3 h-3" /> Operational Impact
                          </div>
                          <div className="prose prose-invert prose-xs text-amber-100/90 leading-normal">
                            <ReactMarkdown>{m.response.impact}</ReactMarkdown>
                          </div>
                        </div>
                      )}

                      {m.response.recommended_actions && m.response.recommended_actions.length > 0 && (
                        <div className="space-y-3 pt-2">
                          <p className="text-[10px] font-bold text-slate-500 uppercase tracking-widest">Recommended Actions</p>
                          <div className="flex flex-wrap gap-2">
                            {m.response.recommended_actions.map((a, i) => (
                              <Button 
                                key={i} 
                                size="sm" 
                                variant="secondary" 
                                className="h-8 text-xs gap-2 bg-indigo-500/10 hover:bg-indigo-500/20 text-indigo-300 border border-indigo-500/20"
                              >
                                {a.title}
                                <ArrowRight className="w-3 h-3" />
                              </Button>
                            ))}
                          </div>
                        </div>
                      )}

                      <div className="flex items-center justify-between pt-4 border-t border-white/5">
                        <div className="flex gap-1">
                          <Button 
                            variant="ghost" 
                            size="icon" 
                            className="h-6 w-6 text-slate-500 hover:text-emerald-400 hover:bg-emerald-500/10"
                            onClick={() => sendFeedback(m.id, 'good')}
                          >
                            <ThumbsUp className="w-3 h-3" />
                          </Button>
                          <Button 
                            variant="ghost" 
                            size="icon" 
                            className="h-6 w-6 text-slate-500 hover:text-red-400 hover:bg-red-500/10"
                            onClick={() => sendFeedback(m.id, 'bad')}
                          >
                            <ThumbsDown className="w-3 h-3" />
                          </Button>
                        </div>
                        <div className="flex items-center gap-2">
                          <span className="text-[9px] text-slate-500 font-bold uppercase tracking-tighter">Confidence</span>
                          <div className="w-16 h-1.5 bg-white/5 rounded-full overflow-hidden">
                            <div 
                              className={`h-full transition-all duration-1000 ${
                                m.response.confidence > 0.8 ? 'bg-emerald-500' : 
                                m.response.confidence > 0.5 ? 'bg-amber-500' : 'bg-red-500'
                              }`} 
                              style={{ width: `${m.response.confidence * 100}%` }}
                            />
                          </div>
                        </div>
                      </div>
                    </div>
                  ) : (
                    <p className="text-sm leading-relaxed">{m.content}</p>
                  )}
                </div>
                <span className="text-[10px] text-slate-600 px-1">
                  {m.timestamp.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}
                </span>
              </div>
            ))}
            
            {isLoading && (
              <div className="flex items-start gap-4">
                <div className="p-2 bg-indigo-500/20 rounded-lg animate-pulse">
                  <Sparkles className="w-4 h-4 text-indigo-400" />
                </div>
                <div className="space-y-2 pt-1">
                  <div className="h-3 w-48 bg-white/5 rounded animate-pulse" />
                  <div className="h-3 w-32 bg-white/5 rounded animate-pulse" />
                </div>
              </div>
            )}
          </div>
        </ScrollArea>

        <div className="p-6 border-t border-white/10 bg-slate-950/50 backdrop-blur-md">
          <div className="relative group">
            <div className="absolute -inset-1 bg-gradient-to-r from-indigo-500 to-purple-500 rounded-xl blur opacity-10 group-focus-within:opacity-30 transition-opacity" />
            <div className="relative flex gap-2">
              <Input 
                value={input}
                onChange={(e) => setInput(e.target.value)}
                onKeyDown={(e) => e.key === 'Enter' && handleSend()}
                placeholder="Type your question..." 
                className="flex-1 bg-slate-900 border-white/10 text-white placeholder:text-slate-600 focus-visible:ring-indigo-500/50 h-11"
              />
              <Button 
                size="icon" 
                className="h-11 w-11 bg-indigo-600 hover:bg-indigo-500 text-white shadow-lg shadow-indigo-500/20"
                onClick={handleSend}
                disabled={isLoading || !input.trim()}
              >
                <Send className="w-4 h-4" />
              </Button>
            </div>
          </div>
          <div className="flex items-center justify-between mt-4">
            <p className="text-[10px] text-slate-600 flex items-center gap-1.5">
              <Info className="w-3 h-3" />
              Powered by Gemini 1.5 Flash
            </p>
            <p className="text-[10px] text-slate-600">
              V2.0 Core
            </p>
          </div>
        </div>
      </SheetContent>
    </Sheet>
  );
};
