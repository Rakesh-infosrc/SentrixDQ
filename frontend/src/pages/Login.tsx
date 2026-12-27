import React, { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useAuth, type UserRole } from '@/contexts/AuthContext';
import { apiPostJson } from '@/lib/api';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Card, CardContent, CardDescription, CardFooter, CardHeader, CardTitle } from '@/components/ui/card';
import { Label } from '@/components/ui/label';
import { Alert, AlertDescription } from '@/components/ui/alert';
import { ShieldCheck, User as UserIcon, Lock, ArrowRight, ArrowLeft, Loader2, Crown } from 'lucide-react';
import { SentrixLogo } from '@/components/icons/SentrixLogo';

type LoginApiResponse = {
    access_token: string;
    username: string;
    role: UserRole;
    allowed_datasources: string[];
    allowed_connections?: string[];
    allowed_tables?: string[];
    allowed_dashboards?: string[];
};

const Login: React.FC = () => {
    const [step, setStep] = useState<1 | 2>(1);
    const [role, setRole] = useState<UserRole | null>(null);
    const [username, setUsername] = useState('');
    const [password, setPassword] = useState('');
    const [error, setError] = useState<string | null>(null);
    const [isSubmitting, setIsSubmitting] = useState(false);

    const { login, isAuthenticated, isLoading } = useAuth();
    const navigate = useNavigate();
    const queryParams = new URLSearchParams(window.location.search);
    const wasExpired = queryParams.get('expired') === 'true';

    // Redirect already authenticated users away from Login page
    React.useEffect(() => {
        if (!isLoading && isAuthenticated && !wasExpired) {
            navigate('/');
        }
    }, [isAuthenticated, isLoading, navigate, wasExpired]);

    const handleRoleSelect = (selectedRole: UserRole) => {
        setRole(selectedRole);
        setStep(2);
        setError(null);
    };

    const handleSubmit = async (e: React.FormEvent) => {
        e.preventDefault();
        setError(null);
        setIsSubmitting(true);

        try {
      const response = await apiPostJson<LoginApiResponse>('/auth/login', {
        username: username.trim(),
        password,
        role: role ?? undefined,
      });

            await login(response);
            navigate('/');
        } catch (err: unknown) {
            const message = err instanceof Error ? err.message : 'Invalid username or password';
            setError(message);
        } finally {
            setIsSubmitting(false);
        }
    };

    const roleLabel =
        role === 'SUPER_ADMIN' ? 'Super Administrator' : role === 'ADMIN' ? 'Administrator' : 'Data Analyst / User';

    return (
        <div className="min-h-screen flex items-center justify-center bg-[#EFF3F7] px-4 relative overflow-hidden">
            <div className="absolute top-0 left-0 w-full h-full bg-[radial-gradient(circle_at_50%_0%,rgba(14,165,233,0.14),transparent_55%)]" />
            <div className="absolute bottom-0 right-0 w-72 h-72 bg-sky-200/40 rounded-full blur-3xl -z-10" />
            <div className="absolute top-1/4 left-1/4 w-48 h-48 bg-teal-200/35 rounded-full blur-3xl -z-10" />

            <div className="w-full max-w-md relative z-10">
                <div className="mb-8 text-center transition-transform duration-500">
                    <div className="flex justify-center mb-3">
                        <SentrixLogo className="h-14 w-14 shadow-lg shadow-sky-500/20" />
                    </div>
                    <h1 className="text-4xl font-extrabold text-slate-900 tracking-tight mb-2">SentrixDQ</h1>
                    <p className="text-slate-500 font-medium text-sm">Databricks-Native Data Quality &amp; Observability</p>
                </div>

                <Card className="rounded-3xl border-slate-200/80 bg-white/90 backdrop-blur-xl shadow-[0_24px_60px_-15px_rgba(15,23,42,0.12)] overflow-hidden">
                    <div className="h-1.5 w-full bg-gradient-to-r from-sky-400 via-cyan-500 to-teal-400" />
                    <CardHeader className="pt-8 px-8">
                        <div className="flex items-center justify-between mb-1">
                            <CardTitle className="text-2xl font-bold text-slate-900">
                                {step === 1 ? 'Select Role' : 'Sign In'}
                            </CardTitle>
                            {step === 2 && (
                                <Button
                                    variant="ghost"
                                    size="sm"
                                    onClick={() => setStep(1)}
                                    className="text-slate-500 hover:text-slate-900 hover:bg-slate-100/50"
                                >
                                    <ArrowLeft className="h-4 w-4 mr-1.5" /> Back
                                </Button>
                            )}
                        </div>
                        <CardDescription className="text-slate-500 text-sm">
                            {step === 1
                                ? 'Choose your access level to proceed'
                                : `Authenticating as ${roleLabel}`}
                        </CardDescription>
                    </CardHeader>

                    <CardContent className="px-8 pb-8">
                        {wasExpired && !error && (
                            <Alert className="mb-6 bg-amber-50 border-amber-100 text-amber-700 animate-in fade-in slide-in-from-top-2 duration-300">
                                <AlertDescription className="font-medium flex items-center gap-2">
                                    <ShieldCheck className="h-4 w-4" />
                                    Session expired due to inactivity. Please log in again.
                                </AlertDescription>
                            </Alert>
                        )}

                        {error && (
                             <Alert variant="destructive" className="mb-6 bg-red-50 border-red-100 text-red-600 animate-in fade-in slide-in-from-top-2 duration-300">
                                <AlertDescription className="font-medium">{error}</AlertDescription>
                            </Alert>
                        )}

                        {step === 1 ? (
                            <div className="grid grid-cols-1 gap-4 pt-2">
                                <Button
                                    variant="outline"
                                    className="h-24 flex flex-col items-center justify-center gap-2 border-slate-200 bg-white hover:bg-violet-50/30 hover:border-violet-300/50 hover:shadow-lg transition-all duration-300 group rounded-xl"
                                    onClick={() => handleRoleSelect('SUPER_ADMIN')}
                                >
                                    <div className="p-2.5 bg-violet-50 rounded-full group-hover:bg-violet-100 transition-colors">
                                        <Crown className="h-6 w-6 text-violet-600 group-hover:scale-110 transition-transform duration-300" />
                                    </div>
                                    <span className="text-slate-900 font-semibold tracking-wide text-sm">Super Administrator</span>
                                </Button>

                                <Button
                                    variant="outline"
                                    className="h-24 flex flex-col items-center justify-center gap-2 border-slate-200 bg-white hover:bg-blue-50/30 hover:border-blue-300/50 hover:shadow-lg transition-all duration-300 group rounded-xl"
                                    onClick={() => handleRoleSelect('ADMIN')}
                                >
                                    <div className="p-2.5 bg-blue-50 rounded-full group-hover:bg-blue-100 transition-colors">
                                        <ShieldCheck className="h-6 w-6 text-blue-600 group-hover:scale-110 transition-transform duration-300" />
                                    </div>
                                    <span className="text-slate-900 font-semibold tracking-wide text-sm">Administrator</span>
                                </Button>

                                <Button
                                    variant="outline"
                                    className="h-24 flex flex-col items-center justify-center gap-2 border-slate-200 bg-white hover:bg-emerald-50/30 hover:border-emerald-300/50 hover:shadow-lg transition-all duration-300 group rounded-xl"
                                    onClick={() => handleRoleSelect('USER')}
                                >
                                    <div className="p-2.5 bg-emerald-50 rounded-full group-hover:bg-emerald-100 transition-colors">
                                        <UserIcon className="h-6 w-6 text-emerald-600 group-hover:scale-110 transition-transform duration-300" />
                                    </div>
                                    <span className="text-slate-900 font-semibold tracking-wide text-sm">Data Analyst / User</span>
                                </Button>
                            </div>
                        ) : (
                            <form onSubmit={handleSubmit} className="space-y-5 pt-2">
                                <div className="space-y-2">
                                    <Label htmlFor="username" className="text-slate-700 font-semibold ml-0.5">Username</Label>
                                    <div className="relative group">
                                        <UserIcon className="absolute left-3.5 top-3 h-4 w-4 text-slate-400 group-focus-within:text-blue-500 transition-colors" />
                                        <Input
                                            id="username"
                                            placeholder="Enter your username"
                                            className="pl-10 h-11 bg-white border-slate-200 text-slate-900 placeholder:text-slate-400 transition-all focus:ring-2 focus:ring-blue-100 focus:border-blue-500 rounded-lg"
                                            value={username}
                                            onChange={(e) => setUsername(e.target.value)}
                                            required
                                            autoFocus
                                        />
                                    </div>
                                </div>

                                <div className="space-y-2">
                                    <Label htmlFor="password" className="text-slate-700 font-semibold ml-0.5">Password</Label>
                                    <div className="relative group">
                                        <Lock className="absolute left-3.5 top-3 h-4 w-4 text-slate-400 group-focus-within:text-blue-500 transition-colors" />
                                        <Input
                                            id="password"
                                            type="password"
                                            placeholder="••••••••"
                                            className="pl-10 h-11 bg-white border-slate-200 text-slate-900 placeholder:text-slate-400 transition-all focus:ring-2 focus:ring-blue-100 focus:border-blue-500 rounded-lg"
                                            value={password}
                                            onChange={(e) => setPassword(e.target.value)}
                                            required
                                        />
                                    </div>
                                </div>

                                <Button
                                    type="submit"
                                    className="w-full bg-blue-600 hover:bg-blue-700 text-white font-bold h-12 transition-all duration-300 rounded-lg shadow-lg shadow-blue-500/20 active:scale-[0.98]"
                                    disabled={isSubmitting}
                                >
                                    {isSubmitting ? (
                                        <Loader2 className="h-5 w-5 animate-spin" />
                                    ) : (
                                        <div className="flex items-center justify-center gap-2">
                                            Sign In <ArrowRight className="h-5 w-5" />
                                        </div>
                                    )}
                                </Button>
                            </form>
                        )}
                    </CardContent>

                    <CardFooter className="flex flex-col gap-1.5 border-t border-slate-50 bg-slate-50/50 py-5 px-8">
                        <p className="text-[10px] text-slate-400 uppercase tracking-[0.2em] font-bold text-center">
                            Trusted by enterprise data teams
                        </p>
                        <p className="text-[11px] text-slate-500 text-center">
                            Powered by{" "}
                            <a
                                href="https://www.infoservices.com/"
                                target="_blank"
                                rel="noopener noreferrer"
                                className="font-semibold text-sky-600 hover:text-sky-700 hover:underline"
                            >
                                Info Services
                            </a>
                        </p>
                    </CardFooter>
                </Card>
            </div>
        </div>
    );
};

export default Login;
