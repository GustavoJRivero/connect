import React, { useEffect, useRef, useState } from "react";
import { Modal } from "@mantine/core";
import { PortalLogin } from "../portal/PortalLogin";
import { portalApi } from "../portal/api";
import { BENEFITS, CONTACT, FAQ_ITEMS, WA_LINK, WIFI_SPOTS, waPlanLink } from "./constants";
import "./landing.css";

type PublicPlan = {
  id: number;
  name: string;
  download_mbps: number;
  upload_mbps: number;
  price?: string;
};

const NAV_LINKS = [
  { href: "#plans", label: "Planes" },
  { href: "#about", label: "Nosotros" },
  { href: "#coverage", label: "Cobertura" },
  { href: "#contact", label: "Contacto" },
];

const STATS = [
  { value: "+2000", label: "Personas confían en Connect" },
  { value: "FTTH", label: "Fibra directo a tu hogar" },
  { value: "Local", label: "Soporte cercano en Quitilipi" },
];

const HERO_SLIDES = [
  {
    id: "hola",
    kicker: "",
    title: "Hola",
    lead: "Somos Connect. Internet rápido, estable y sin cortes.",
    cta: "Saber más",
    href: "#plans",
  },
  {
    id: "fibra",
    kicker: "Red FTTH",
    title: "Fibra real",
    lead: "Lo que contratás es lo que recibís. Velocidad de punta a punta, directo a tu hogar.",
    cta: "Ver planes",
    href: "#plans",
  },
  {
    id: "wifi",
    kicker: "WiFi libre",
    title: "En la ciudad",
    lead: "Conectate gratis en Espacio Verde y Plaza Central. Connect también se vive afuera de casa.",
    cta: "Ver puntos",
    href: "#wifi",
  },
] as const;

const BUBBLES = [
  { id: "b1", size: 220, left: "78%", top: "12%", depth: -0.08, delay: "0s" },
  { id: "b2", size: 140, left: "8%", top: "28%", depth: -0.14, delay: "1.2s" },
  { id: "b3", size: 90, left: "62%", top: "58%", depth: -0.05, delay: "0.4s" },
  { id: "b4", size: 180, left: "18%", top: "72%", depth: -0.18, delay: "2s" },
  { id: "b5", size: 70, left: "88%", top: "46%", depth: -0.1, delay: "0.8s" },
  { id: "b6", size: 120, left: "42%", top: "18%", depth: -0.06, delay: "1.6s" },
] as const;

function IconWhatsApp({ size = 20 }: { size?: number }) {
  return (
    <svg viewBox="0 0 24 24" width={size} height={size} fill="currentColor" aria-hidden="true">
      <path d="M17.472 14.382c-.297-.149-1.758-.867-2.03-.967-.273-.099-.471-.148-.67.15-.197.297-.767.966-.94 1.164-.173.199-.347.223-.644.075-.297-.15-1.255-.463-2.39-1.475-.883-.788-1.48-1.761-1.653-2.059-.173-.297-.018-.458.13-.606.134-.133.298-.347.446-.52.149-.174.198-.298.298-.497.099-.198.05-.371-.025-.52-.075-.149-.669-1.612-.916-2.207-.242-.579-.487-.5-.669-.51-.173-.008-.371-.01-.57-.01-.198 0-.52.074-.792.372-.272.297-1.04 1.016-1.04 2.479 0 1.462 1.065 2.875 1.213 3.074.149.198 2.096 3.2 5.077 4.487.709.306 1.262.489 1.694.625.712.227 1.36.195 1.871.118.571-.085 1.758-.719 2.006-1.413.248-.694.248-1.289.173-1.413-.074-.124-.272-.198-.57-.347m-5.421 7.403h-.004a9.87 9.87 0 01-5.031-1.378l-.361-.214-3.741.982.998-3.648-.235-.374a9.86 9.86 0 01-1.51-5.26c.001-5.45 4.436-9.884 9.888-9.884 2.64 0 5.122 1.03 6.988 2.898a9.825 9.825 0 012.893 6.994c-.003 5.45-4.437 9.884-9.885 9.884m8.413-18.297A11.815 11.815 0 0012.05 0C5.495 0 .16 5.335.157 11.892c0 2.096.547 4.142 1.588 5.945L.057 24l6.305-1.654a11.882 11.882 0 005.683 1.448h.005c6.554 0 11.89-5.335 11.893-11.893a11.821 11.821 0 00-3.48-8.413z" />
    </svg>
  );
}

function IconInstagram({ size = 18 }: { size?: number }) {
  return (
    <svg viewBox="0 0 24 24" width={size} height={size} fill="currentColor" aria-hidden="true">
      <path d="M7.8 2h8.4A5.8 5.8 0 0 1 22 7.8v8.4A5.8 5.8 0 0 1 16.2 22H7.8A5.8 5.8 0 0 1 2 16.2V7.8A5.8 5.8 0 0 1 7.8 2zm0 1.8A4 4 0 0 0 3.8 7.8v8.4a4 4 0 0 0 4 4h8.4a4 4 0 0 0 4-4V7.8a4 4 0 0 0-4-4H7.8zm8.95 1.35a1.15 1.15 0 1 1 0 2.3 1.15 1.15 0 0 1 0-2.3zM12 7a5 5 0 1 1 0 10 5 5 0 0 1 0-10zm0 1.8a3.2 3.2 0 1 0 0 6.4 3.2 3.2 0 0 0 0-6.4z" />
    </svg>
  );
}

function IconFacebook({ size = 18 }: { size?: number }) {
  return (
    <svg viewBox="0 0 24 24" width={size} height={size} fill="currentColor" aria-hidden="true">
      <path d="M14.5 8.5V6.8c0-.7.5-1.3 1.3-1.3H17V3h-2.1C12.4 3 11 4.6 11 6.7v1.8H9v2.7h2V21h3.5v-9.8h2.3l.4-2.7h-2.7z" />
    </svg>
  );
}

function formatPrice(raw?: string) {
  const amount = Number(raw);
  if (!Number.isFinite(amount) || amount <= 0) return "";
  return new Intl.NumberFormat("es-AR", {
    style: "currency",
    currency: "ARS",
    maximumFractionDigits: 0,
  }).format(amount);
}

function Reveal({ children, delay = 0, className = "" }: { children: React.ReactNode; delay?: number; className?: string }) {
  const ref = useRef<HTMLDivElement>(null);
  const [visible, setVisible] = useState(false);

  useEffect(() => {
    const node = ref.current;
    if (!node) return;
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      setVisible(true);
      return;
    }
    const observer = new IntersectionObserver(
      ([entry]) => {
        if (entry.isIntersecting) {
          setVisible(true);
          observer.unobserve(node);
        }
      },
      { threshold: 0.16, rootMargin: "0px 0px -48px 0px" },
    );
    observer.observe(node);
    return () => observer.disconnect();
  }, []);

  return (
    <div
      ref={ref}
      className={`ld-reveal ${visible ? "is-visible" : ""} ${className}`.trim()}
      style={{ transitionDelay: `${delay}ms` }}
    >
      {children}
    </div>
  );
}

function Bubbles() {
  return (
    <div className="ld-bubbles" aria-hidden="true">
      {BUBBLES.map((bubble) => (
        <span
          key={bubble.id}
          className="ld-bubble"
          style={{
            width: bubble.size,
            height: bubble.size,
            left: bubble.left,
            top: bubble.top,
            animationDelay: bubble.delay,
            ["--depth" as keyof React.CSSProperties]: bubble.depth,
          } as React.CSSProperties}
        />
      ))}
    </div>
  );
}

export function LandingPage(props: { onLoggedIn: () => void }) {
  const rootRef = useRef<HTMLDivElement>(null);
  const valuesRef = useRef<HTMLElement>(null);
  const [navOpen, setNavOpen] = useState(false);
  const [loginOpen, setLoginOpen] = useState(() => /^\/(invoices|connection|complaints|notices)\/?$/.test(window.location.pathname));
  const [faqOpenId, setFaqOpenId] = useState<string | null>(FAQ_ITEMS[0].id);
  const [plans, setPlans] = useState<PublicPlan[]>([]);
  const [scrolled, setScrolled] = useState(false);
  const [slide, setSlide] = useState(0);
  const [paused, setPaused] = useState(false);

  useEffect(() => {
    portalApi
      .publicPlans()
      .then((res: unknown) => {
        if (Array.isArray(res)) setPlans(res as PublicPlan[]);
      })
      .catch(() => setPlans([]));
  }, []);

  useEffect(() => {
    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const previous = document.documentElement.style.scrollBehavior;
    if (!reduce) document.documentElement.style.scrollBehavior = "smooth";

    const onScroll = () => {
      const y = window.scrollY;
      setScrolled(y > 18);
      const root = rootRef.current;
      if (!root || reduce) return;
      root.style.setProperty("--scroll", `${y}px`);
      root.style.setProperty("--hero-leave", String(Math.min(1, y / Math.max(window.innerHeight * 0.8, 1))));

      const values = valuesRef.current;
      if (values) {
        const rect = values.getBoundingClientRect();
        const progress = Math.min(1, Math.max(0, (window.innerHeight * 0.7 - rect.top) / Math.max(rect.height * 0.55, 1)));
        values.style.setProperty("--values-p", progress.toFixed(3));
      }
    };

    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => {
      document.documentElement.style.scrollBehavior = previous;
      window.removeEventListener("scroll", onScroll);
    };
  }, []);

  useEffect(() => {
    if (!navOpen) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setNavOpen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [navOpen]);

  useEffect(() => {
    if (paused || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const timer = window.setInterval(() => {
      setSlide((current) => (current + 1) % HERO_SLIDES.length);
    }, 6500);
    return () => window.clearInterval(timer);
  }, [paused, slide]);

  const featuredId = plans.length >= 2
    ? plans.reduce((best, plan) => (plan.download_mbps > best.download_mbps ? plan : best), plans[0]).id
    : null;
  const currentSlide = HERO_SLIDES[slide];

  return (
    <div className="landing-root" ref={rootRef}>
      <Bubbles />

      <header className={`ld-header ${scrolled ? "is-scrolled" : ""}`}>
        <nav className="ld-nav" aria-label="Principal">
          <a href="#hero" className="ld-brand" aria-label="Connect – inicio">
            <img src="/img/logo.png" alt="Connect" className="ld-logo" />
          </a>

          <div className="ld-nav-links">
            {NAV_LINKS.map(({ href, label }) => (
              <a key={href} href={href} className="ld-nav-link">
                {label}
              </a>
            ))}
          </div>

          <div className="ld-nav-actions">
            <button type="button" className="ld-btn ld-btn-purple" onClick={() => setLoginOpen(true)}>
              Soy cliente
            </button>
            <button
              type="button"
              className="ld-hamburger"
              onClick={() => setNavOpen(true)}
              aria-label="Abrir menú"
              aria-expanded={navOpen}
            >
              <span />
              <span />
              <span />
            </button>
          </div>
        </nav>
      </header>

      {navOpen ? <div className="ld-drawer-overlay" onClick={() => setNavOpen(false)} aria-hidden="true" /> : null}

      <div className={`ld-drawer ${navOpen ? "open" : ""}`} aria-hidden={!navOpen}>
        <button type="button" className="ld-drawer-close" onClick={() => setNavOpen(false)} aria-label="Cerrar menú">
          ✕
        </button>
        {NAV_LINKS.map(({ href, label }) => (
          <a key={href} href={href} className="ld-drawer-link" onClick={() => setNavOpen(false)}>
            {label}
          </a>
        ))}
        <button
          type="button"
          className="ld-btn ld-btn-purple"
          onClick={() => {
            setNavOpen(false);
            setLoginOpen(true);
          }}
        >
          Soy cliente
        </button>
      </div>

      <a href={WA_LINK} target="_blank" rel="noopener noreferrer" aria-label="Contactar por WhatsApp" className="ld-wa-float">
        <IconWhatsApp size={26} />
      </a>

      <main>
        <section
          id="hero"
          aria-label="Inicio"
          className="ld-hero"
          onMouseEnter={() => setPaused(true)}
          onMouseLeave={() => setPaused(false)}
        >
          <button
            type="button"
            className="ld-hero-arrow ld-hero-arrow-prev"
            aria-label="Slide anterior"
            onClick={() => setSlide((current) => (current - 1 + HERO_SLIDES.length) % HERO_SLIDES.length)}
          >
            ‹
          </button>
          <button
            type="button"
            className="ld-hero-arrow ld-hero-arrow-next"
            aria-label="Slide siguiente"
            onClick={() => setSlide((current) => (current + 1) % HERO_SLIDES.length)}
          >
            ›
          </button>

          <div className="ld-hero-copy" key={currentSlide.id}>
            {currentSlide.kicker ? (
              <p className="ld-kicker ld-kicker-light">{currentSlide.kicker}</p>
            ) : null}
            <h1>{currentSlide.title}</h1>
            <p className="ld-hero-lead">{currentSlide.lead}</p>
            <a href={currentSlide.href} className="ld-btn ld-btn-ink ld-btn-lg">
              {currentSlide.cta}
            </a>
          </div>

          <div className="ld-hero-dots" role="tablist" aria-label="Mensajes destacados">
            {HERO_SLIDES.map((item, index) => (
              <button
                key={item.id}
                type="button"
                role="tab"
                aria-selected={index === slide}
                aria-label={item.title}
                className={`ld-hero-dot ${index === slide ? "is-active" : ""}`}
                onClick={() => setSlide(index)}
              />
            ))}
          </div>

          <a href="#plans" className="ld-scroll-cue" aria-label="Bajar a planes">
            <span className="ld-scroll-wheel" />
          </a>
        </section>

        <section id="plans" aria-label="Planes" className="ld-section ld-section-light">
          <div className="ld-wrap">
            <Reveal>
              <header className="ld-section-head">
                <p className="ld-kicker">Elegí el plan que mejor va con vos</p>
                <h2>Planes de fibra para tu casa</h2>
                <p>Velocidad real, precio claro y una instalación pensada para que te olvides de los cortes.</p>
              </header>
            </Reveal>

            {plans.length > 0 ? (
              <div className="ld-plan-grid">
                {plans.map((plan, index) => {
                  const featured = plan.id === featuredId;
                  const price = formatPrice(plan.price);
                  return (
                    <Reveal key={plan.id} delay={index * 90}>
                      <article className={`ld-plan-card ${featured ? "is-featured" : ""}`}>
                        {featured ? <p className="ld-plan-badge">Mayor velocidad</p> : null}
                        <h3>{plan.name}</h3>
                        {price ? (
                          <p className="ld-plan-price">
                            {price}
                            <span>/ mes</span>
                          </p>
                        ) : (
                          <p className="ld-plan-price">Consultar</p>
                        )}
                        <p className="ld-plan-note">Instalación gratuita</p>
                        <a
                          href={waPlanLink(plan.name)}
                          target="_blank"
                          rel="noopener noreferrer"
                          className={`ld-btn ${featured ? "ld-btn-purple" : "ld-btn-ink"}`}
                        >
                          Lo quiero
                        </a>
                      </article>
                    </Reveal>
                  );
                })}
              </div>
            ) : (
              <p className="ld-empty">Estamos actualizando los planes. Escribinos y te pasamos las opciones vigentes.</p>
            )}
          </div>
        </section>

        <section id="about" ref={valuesRef} aria-label="Somos Connect" className="ld-section ld-section-light ld-values">
          <div className="ld-wrap">
            <Reveal>
              <header className="ld-section-head">
                <p className="ld-kicker">Nosotros</p>
                <h2>Nuestra forma de conectar</h2>
                <p>Internet por fibra óptica real, simétrica, sin cortes.</p>
              </header>
            </Reveal>

            <div className="ld-values-grid">
              <div className="ld-values-media">
                <div className="ld-values-photo">
                  <img src="/img/fibra-rack.png" alt="Fibra óptica Connect" />
                </div>
              </div>
              {BENEFITS.map((benefit, index) => (
                <Reveal key={benefit.id} delay={index * 70} className="ld-value-card">
                  <h3>{benefit.title}</h3>
                  <p>{benefit.desc}</p>
                </Reveal>
              ))}
              <Reveal delay={120} className="ld-value-card ld-value-card-accent">
                <h3>Cuando internet funciona bien</h3>
                <p>Todo funciona mejor. Por eso apostamos a una conexión estable, rápida y sin interrupciones.</p>
              </Reveal>
            </div>
          </div>
        </section>

        <section id="benefits" aria-label="Connect en números" className="ld-section">
          <div className="ld-wrap">
            <div className="ld-stat-grid">
              {STATS.map((stat, index) => (
                <Reveal key={stat.label} delay={index * 80} className="ld-stat-card">
                  <strong>{stat.value}</strong>
                  <span>{stat.label}</span>
                </Reveal>
              ))}
            </div>
          </div>
        </section>

        <section id="wifi" aria-label="WiFi libre en la ciudad" className="ld-section ld-section-light">
          <div className="ld-wrap">
            <Reveal>
              <header className="ld-section-head">
                <p className="ld-kicker">WiFi libre</p>
                <h2>Descubrí todo lo que Connect tiene para vos</h2>
                <p>Tanto si ya sos cliente, como si estás a punto de serlo.</p>
              </header>
            </Reveal>
            <div className="ld-promo-grid">
              <Reveal className="ld-promo-card ld-promo-wide">
                <div className="ld-promo-copy">
                  <p className="ld-kicker">En la ciudad</p>
                  <h3>WiFi gratis en Quitilipi</h3>
                  <p>Puntos de acceso gratuito en lugares estratégicos para que te conectes cuando salís.</p>
                  <a href="#coverage" className="ld-btn ld-btn-purple">Saber más</a>
                </div>
                <img src="/img/wifi-neon.png" alt="" className="ld-promo-art" />
              </Reveal>
              {WIFI_SPOTS.map((spot, index) => (
                <Reveal key={spot.id} delay={index * 80} className="ld-promo-card ld-promo-spot">
                  <p className="ld-kicker">Punto WiFi</p>
                  <h3>{spot.name}</h3>
                  <p>{spot.detail}</p>
                </Reveal>
              ))}
            </div>
          </div>
        </section>

        <section className="ld-section ld-section-plain" aria-label="Portal de clientes">
          <div className="ld-wrap">
            <Reveal className="ld-split-card">
              <div>
                <p className="ld-kicker">Portal clientes</p>
                <h2>Tu cuenta, a un clic</h2>
                <p className="ld-about-lead">
                  Entrá al portal para ver facturas, el estado de tu conexión y avisos. Si ya sos cliente, es el lugar más rápido para resolver.
                </p>
                <ul className="ld-check-list">
                  <li>Consultá tus facturas</li>
                  <li>Revisá el estado de tu conexión</li>
                  <li>Enterate de avisos y reclamos</li>
                </ul>
                <button type="button" className="ld-btn ld-btn-purple" onClick={() => setLoginOpen(true)}>
                  Ingresar al portal
                </button>
              </div>
              <div className="ld-split-visual">
                <img src="/img/phone-wifi.png" alt="" />
              </div>
            </Reveal>
          </div>
        </section>

        <section id="coverage" aria-label="Área de cobertura" className="ld-section ld-section-light">
          <div className="ld-wrap">
            <Reveal>
              <header className="ld-section-head">
                <p className="ld-kicker">Cobertura</p>
                <h2>Estamos en Quitilipi</h2>
                <p>Consultanos si tu zona ya tiene fibra Connect.</p>
              </header>
            </Reveal>
            <Reveal delay={80} className="ld-map">
              <iframe
                title="Cobertura Connect en Quitilipi"
                loading="lazy"
                referrerPolicy="no-referrer-when-downgrade"
                src="https://www.openstreetmap.org/export/embed.html?bbox=-60.2264%2C-26.8815%2C-60.2124%2C-26.8695&layer=mapnik&marker=-26.875545%2C-60.219452"
                allowFullScreen
              />
            </Reveal>
          </div>
        </section>

        <section id="faq" aria-label="Preguntas frecuentes" className="ld-section ld-section-light">
          <div className="ld-wrap ld-faq-wrap">
            <Reveal>
              <header className="ld-section-head">
                <p className="ld-kicker">Dudas</p>
                <h2>Preguntas frecuentes</h2>
              </header>
            </Reveal>
            <div className="ld-faq-list">
              {FAQ_ITEMS.map((item) => {
                const open = faqOpenId === item.id;
                return (
                  <div key={item.id} className={`ld-faq-item ${open ? "is-open" : ""}`}>
                    <button type="button" aria-expanded={open} onClick={() => setFaqOpenId(open ? null : item.id)}>
                      {item.question}
                      <span aria-hidden="true">{open ? "–" : "+"}</span>
                    </button>
                    <div className="ld-faq-answer">
                      <p>{item.answer}</p>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        </section>

        <section id="contact" aria-label="Contacto" className="ld-help">
          <div className="ld-wrap">
            <Reveal>
              <h2>¿Necesitás ayuda?</h2>
              <p>Escribinos, llamanos o acercate a la oficina. Estamos en Quitilipi para resolver.</p>
              <a href={WA_LINK} target="_blank" rel="noopener noreferrer" className="ld-btn ld-btn-purple ld-btn-lg">
                Escribinos por WhatsApp
                <IconWhatsApp size={18} />
              </a>
            </Reveal>
            <div className="ld-contact-grid">
              <Reveal className="ld-contact-card">
                <p>Visitanos</p>
                <strong>{CONTACT.address}</strong>
              </Reveal>
              <Reveal delay={80} className="ld-contact-card">
                <p>Llamanos</p>
                <a href={`tel:+${CONTACT.phone.replace(/\D/g, "")}`}>{CONTACT.phone}</a>
              </Reveal>
              <Reveal delay={160} className="ld-contact-card">
                <p>Escribinos</p>
                <a href={`mailto:${CONTACT.email}`}>{CONTACT.email}</a>
              </Reveal>
            </div>
          </div>
        </section>
      </main>

      <footer className="ld-footer">
        <div className="ld-wrap ld-footer-grid">
          <div>
            <img src="/img/logo.png" alt="Connect" className="ld-logo ld-logo-light" />
            <p>Rápido. Estable. Seguro y sin cortes.</p>
          </div>
          <div className="ld-socials">
            <a href="https://www.instagram.com/connect.fo/" target="_blank" rel="noopener noreferrer">
              <IconInstagram />
              Instagram
            </a>
            <a href="https://www.facebook.com/connect.fo/" target="_blank" rel="noopener noreferrer">
              <IconFacebook />
              Facebook
            </a>
            <a href={WA_LINK} target="_blank" rel="noopener noreferrer">
              <IconWhatsApp size={18} />
              WhatsApp
            </a>
          </div>
        </div>
        <p className="ld-copyright">© CONNECT SRL 2027</p>
      </footer>

      <Modal
        opened={loginOpen}
        onClose={() => setLoginOpen(false)}
        centered
        size="sm"
        radius="lg"
        padding="xl"
        withCloseButton
        overlayProps={{ backgroundOpacity: 0.55, blur: 6 }}
      >
        <PortalLogin
          embedded
          onLoggedIn={() => {
            setLoginOpen(false);
            props.onLoggedIn();
          }}
        />
      </Modal>
    </div>
  );
}
