import { useCallback, useEffect } from 'react';
import ReactFlow, { 
  Background, 
  Controls, 
  MiniMap, 
  useNodesState, 
  useEdgesState, 
  addEdge,
  MarkerType,
  Handle,
  Position,
  Panel
} from 'reactflow';
import 'reactflow/dist/style.css';
import { Badge } from '@/components/ui/badge';
import { cn } from '@/lib/utils';
import { Database, ChevronRight, Share2 } from 'lucide-react';

// Neutral, uniform style for all nodes
const NODE_STYLE = {
  bg: 'bg-white', 
  border: 'border-slate-200', 
  text: 'text-slate-900',
  glow: 'shadow-slate-200/50',
  hex: '#f8fafc'
};

const MedallionNode = ({ data }: { data: any }) => {
  const hasFailures = data.failed_rules_count > 0;

  return (
    <div className={cn(
      "px-5 py-4 rounded-2xl border-2 shadow-xl min-w-[240px] transition-all duration-300 hover:scale-105",
      hasFailures ? "border-red-500 bg-red-50/10 shadow-red-100" : "hover:border-blue-400",
      NODE_STYLE.bg,
      !hasFailures && NODE_STYLE.border,
      NODE_STYLE.glow,
      NODE_STYLE.text
    )}>
      <Handle type="target" position={Position.Top} className="w-2.5 h-2.5 !bg-slate-300 border-0" />
      
      <div className="flex flex-col gap-2">
        <div className="flex items-center justify-between mb-1 opacity-60">
           <div className="text-[10px] font-black uppercase tracking-widest text-slate-400 font-sans">TABLE ASSET</div>
           <Database className={cn("h-4 w-4", hasFailures ? "text-red-500" : "text-slate-400")} />
        </div>
        <div className="flex items-center justify-between">
           <div className="font-mono text-sm font-black truncate max-w-[170px] text-slate-900">
             {data.label}
           </div>
           {hasFailures && (
              <Badge variant="destructive" className="bg-red-500 text-[9px] font-black h-5 px-1.5 animate-pulse">
                {data.failed_rules_count} FAIL
              </Badge>
           )}
        </div>
        <div className="flex items-center justify-between mt-1">
           <div className="text-[10px] font-bold text-blue-600 flex items-center gap-1 group-hover:underline">
              Exploration Hub <ChevronRight className="h-3 w-3" />
           </div>
           {data.last_run && (
             <div className="text-[9px] font-bold text-slate-400 uppercase">
                Last Run: {new Date(data.last_run).toLocaleDateString()}
             </div>
           )}
        </div>
      </div>

      <Handle type="source" position={Position.Bottom} className="w-2.5 h-2.5 !bg-slate-300 border-0" />
    </div>
  );
};

// New Source Node Component
const SourceNode = ({ data }: { data: any }) => {
  const isCloud = ["s3", "adls"].includes(data.source_type);
  
  return (
    <div className="px-5 py-3 rounded-full border-2 border-slate-200 bg-slate-50 shadow-lg min-w-[200px] transition-all hover:border-slate-400 flex items-center gap-3">
      {/* Handled for Source nodes - Source only (points downstream to Bronze) */}
      {/* Actually as per DAG it's Source -> Bronze, so Source is the 'source' */}
      <Handle type="source" position={Position.Bottom} className="w-2.5 h-2.5 !bg-slate-300 border-0" />
      <Handle type="target" position={Position.Top} className="w-2.5 h-2.5 !bg-slate-300 border-0 hidden" />

      <div className={cn(
        "p-2 rounded-full",
        isCloud ? "bg-blue-100 text-blue-600" : "bg-emerald-100 text-emerald-600"
      )}>
        {isCloud ? <Share2 className="h-4 w-4" /> : <Database className="h-4 w-4" />}
      </div>
      
      <div className="flex flex-col">
        <div className="text-[9px] font-black text-slate-400 uppercase tracking-tighter leading-none mb-0.5">
          {data.source_label}
        </div>
        <div className="text-xs font-bold text-slate-800 truncate max-w-[140px] font-mono">
           {data.label}
        </div>
      </div>
    </div>
  );
};

const nodeTypes = {
  medallion: MedallionNode,
  source: SourceNode
};

interface LineageFlowProps {
  data: {
    nodes: any[];
    edges: any[];
  } | null;
  onNodeClick?: (node: any) => void;
}

export default function LineageFlow({ data, onNodeClick }: LineageFlowProps) {
  const [nodes, setNodes, onNodesChange] = useNodesState([]);
  const [edges, setEdges, onEdgesChange] = useEdgesState([]);

  useEffect(() => {
    if (data) {
      // Deep clone to avoid mutations
      setNodes(data.nodes.map(n => ({
        ...n,
        type: n.type || 'medallion',
        data: { ...n.data }
      })));
      
      setEdges(data.edges.map(e => ({
        ...e,
        animated: true,
        style: { stroke: '#94a3b8', strokeWidth: 2 },
        markerEnd: { type: MarkerType.ArrowClosed, color: '#94a3b8' }
      })));
    }
  }, [data]);

  const onConnect = useCallback((params: any) => setEdges((eds) => addEdge(params, eds)), []);

  if (!data) return null;

  return (
    <div className="h-full w-full bg-slate-50 relative">
      <ReactFlow
        nodes={nodes}
        edges={edges}
        onNodesChange={onNodesChange}
        onEdgesChange={onEdgesChange}
        onConnect={onConnect}
        onNodeClick={(_event, node) => onNodeClick?.(node)}
        nodeTypes={nodeTypes}
        fitView
        className="lineage-graph"
      >
        <Background gap={20} color="#e2e8f0" />
        <Controls showInteractive={false} className="bg-white shadow-xl border-slate-200" />
        <MiniMap 
          nodeColor={() => NODE_STYLE.hex}
          className="border-slate-200 shadow-xl"
        />
        
        {/* Removed Medallion Layer Panel per request */}
      </ReactFlow>
    </div>
  );
}
