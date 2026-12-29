import React, { useEffect, useRef, useState } from "react";
import { Modal } from "@mantine/core";
import { PortalLogin } from "../portal/PortalLogin";
import { portalApi } from "../portal/api";
import { BENEFITS, CONTACT, FAQ_ITEMS, HERO_SLIDES, WA_LINK } from "./constants";
import "./landing.css";

type PublicPlan = {
  id: number;
  name: string;
  download_mbps: number;
  upload_mbps: number;
  price?: string;
};

const NAV_LINKS = [
  { href: "#hero", label: "HOME" },
  { href: "#plans", label: "PLANES" },
  { href: "#about", label: "NOSOTROS" },
  { href: "#contact", label: "CONTACTO" },
];

const PILLARS = [
  { id: "clients", big: "+2000", isNum: true, sub: "PERSONAS CONFÍAN\nEN CONNECT" },
  { id: "speed", big: "VELOCIDAD REAL", isNum: false, sub: "LO QUE CONTRATÁS,\nES LO QUE RECIBÍS" },
  { id: "support", big: "ATENCIÓN LOCAL", isNum: false, sub: "SOPORTE CERCANO,\nRÁPIDO Y RESOLUTIVO" },
];

function IconWhatsApp({ size = 20 }: { size?: number }) {
  return (
    <svg viewBox="0 0 24 24" width={size} height={size} fill="currentColor" aria-hidden="true" style={{ flexShrink: 0 }}>
      <path d="M17.472 14.382c-.297-.149-1.758-.867-2.03-.967-.273-.099-.471-.148-.67.15-.197.297-.767.966-.94 1.164-.173.199-.347.223-.644.075-.297-.15-1.255-.463-2.39-1.475-.883-.788-1.48-1.761-1.653-2.059-.173-.297-.018-.458.13-.606.134-.133.298-.347.446-.52.149-.174.198-.298.298-.497.099-.198.05-.371-.025-.52-.075-.149-.669-1.612-.916-2.207-.242-.579-.487-.5-.669-.51-.173-.008-.371-.01-.57-.01-.198 0-.52.074-.792.372-.272.297-1.04 1.016-1.04 2.479 0 1.462 1.065 2.875 1.213 3.074.149.198 2.096 3.2 5.077 4.487.709.306 1.262.489 1.694.625.712.227 1.36.195 1.871.118.571-.085 1.758-.719 2.006-1.413.248-.694.248-1.289.173-1.413-.074-.124-.272-.198-.57-.347m-5.421 7.403h-.004a9.87 9.87 0 01-5.031-1.378l-.361-.214-3.741.982.998-3.648-.235-.374a9.86 9.86 0 01-1.51-5.26c.001-5.45 4.436-9.884 9.888-9.884 2.64 0 5.122 1.03 6.988 2.898a9.825 9.825 0 012.893 6.994c-.003 5.45-4.437 9.884-9.885 9.884m8.413-18.297A11.815 11.815 0 0012.05 0C5.495 0 .16 5.335.157 11.892c0 2.096.547 4.142 1.588 5.945L.057 24l6.305-1.654a11.882 11.882 0 005.683 1.448h.005c6.554 0 11.89-5.335 11.893-11.893a11.821 11.821 0 00-3.48-8.413z" />
    </svg>
  );
}

function Reveal({ children, delay = 0, className = "" }: { children: React.ReactNode; delay?: number; className?: string }) {
  const ref = useRef<HTMLDivElement>(null);
  const [visible, setVisible] = useState(false);

  useEffect(() => {
    const node = ref.current;
    if (!node) return;
    const observer = new IntersectionObserver(
      ([entry]) => {
        if (entry.isIntersecting) {
          setVisible(true);
          observer.unobserve(node);
        }
      },
      { threshold: 0.12, rootMargin: "0px 0px -40px 0px" },
    );
    observer.observe(node);
    return () => observer.disconnect();
  }, []);

  return (
    <div
      ref={ref}
      className={className}
      style={{
        opacity: visible ? 1 : 0,
        transform: visible ? "translate3d(0, 0, 0)" : "translate3d(0, 36px, 0)",
        transition: `opacity 800ms cubic-bezier(0.22, 1, 0.36, 1) ${delay}ms, transform 800ms cubic-bezier(0.22, 1, 0.36, 1) ${delay}ms`,
      }}
    >
      {children}
    </div>
  );
}

export function LandingPage(props: { onLoggedIn: () => void }) {
  const [navOpen, setNavOpen] = useState(false);
  // Los links directos a una sección del portal (como /invoices) abren el ingreso.
  const [loginOpen, setLoginOpen] = useState(() => /^\/(invoices|connection|complaints|notices)\/?$/.test(window.location.pathname));
  const [heroSlide, setHeroSlide] = useState(0);
  const [faqOpenId, setFaqOpenId] = useState<string | null>(null);
  const [waVisible, setWaVisible] = useState(false);
  const [plans, setPlans] = useState<PublicPlan[]>([]);
  const touchX = useRef(0);

  useEffect(() => {
    portalApi
      .publicPlans()
      .then((res: unknown) => {
        if (Array.isArray(res)) setPlans(res as PublicPlan[]);
      })
      .catch(() => {
        setPlans([]);
      });
  }, []);

  const totalSlides = HERO_SLIDES.length;
  const goTo = (idx: number) => setHeroSlide(((idx % totalSlides) + totalSlides) % totalSlides);

  useEffect(() => {
    const timer = setInterval(() => {
      setHeroSlide((prev) => (prev + 1) % totalSlides);
    }, 7000);
    return () => clearInterval(timer);
  }, [totalSlides]);

  useEffect(() => {
    const hero = document.getElementById("hero");
    if (!hero) return;
    const observer = new IntersectionObserver(([entry]) => setWaVisible(!entry.isIntersecting), { threshold: 0 });
    observer.observe(hero);
    return () => observer.disconnect();
  }, []);

  return (
    <div className="landing-root">
      {/* ── Navbar ── */}
      <header className="ld-header">
        <nav className="ld-nav">
          <a href="#hero" aria-label="Connect – inicio">
            <img src="/img/logo.png" alt="Connect" className="ld-logo" />
          </a>

          <div className="ld-nav-links">
            {NAV_LINKS.map(({ href, label }) => (
              <a key={href} href={href} className="ld-nav-link">
                {label}
              </a>
            ))}
            <button type="button" className="ld-portal-btn" onClick={() => setLoginOpen(true)}>
              PORTAL CLIENTES
            </button>
          </div>

          <div className="ld-nav-mobile-actions">
            <button type="button" className="ld-portal-btn" onClick={() => setLoginOpen(true)}>
              PORTAL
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

      <div className={`ld-drawer ${navOpen ? "open" : ""}`} aria-label="Menú de navegación">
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
          className="ld-portal-btn"
          onClick={() => {
            setNavOpen(false);
            setLoginOpen(true);
          }}
        >
          PORTAL CLIENTES
        </button>
      </div>

      {/* ── Floating WhatsApp ── */}
      <a
        href={WA_LINK}
        target="_blank"
        rel="noopener noreferrer"
        aria-label="Contactar por WhatsApp"
        className={`ld-wa-float ${waVisible ? "visible" : ""}`}
      >
        <IconWhatsApp size={28} />
      </a>

      <main>
        {/* ── Hero ── */}
        <section
          id="hero"
          aria-label="Inicio"
          className="ld-hero"
          onTouchStart={(e) => { touchX.current = e.touches[0].clientX; }}
          onTouchEnd={(e) => {
            const dx = e.changedTouches[0].clientX - touchX.current;
            if (Math.abs(dx) > 50) goTo(dx < 0 ? heroSlide + 1 : heroSlide - 1);
          }}
        >
          <div className="ld-hero-glow" />

          {/* Slide 1 */}
          <div className={`ld-hero-slide ${heroSlide === 0 ? "active" : ""}`}>
            <div className="ld-hero-fiber-mobile">
              <img src="/img/hero-fiber.png" alt="" aria-hidden="true" />
            </div>
            <div className="ld-hero-fiber-desktop">
              <img src="/img/fibra-desktop-hero.png" alt="" aria-hidden="true" />
            </div>
            <div className="ld-hero-content">
              <div className="ld-hero-text-col">
                <h2 className="ld-hero-h2">
                  TU<br />CONEXIÓN<br />SUBE DE<br />NIVEL
                </h2>
                <p className="ld-hero-sub">
                  RÁPIDO Y<br />SIN CORTES
                </p>
                <a href={WA_LINK} target="_blank" rel="noopener noreferrer" className="ld-hero-cta">
                  CONSULTAR AHORA
                  <IconWhatsApp size={16} />
                </a>
              </div>
            </div>
          </div>

          {/* Slide 2 */}
          <div className={`ld-hero-slide ${heroSlide === 1 ? "active" : ""}`}>
            <div className="ld-hero-progress-desktop">
              <img src="/img/hero-progress.png" alt="" aria-hidden="true" />
            </div>
            <div className="ld-hero-content">
              <div className="ld-hero-text-col-wide">
                <h2 className="ld-hero-h2 ld-hero-h2-sm">
                  MÁS<br />VELOCIDAD,
                </h2>
                <h2 className="ld-hero-h2 ld-hero-h2-sm" style={{ marginTop: "0.75rem" }}>
                  MÁS<br />RENDIMIENTO
                </h2>
                <img src="/img/hero-progress.png" alt="" aria-hidden="true" className="ld-hero-progress-mobile" />
                <a href="#plans" className="ld-hero-cta ld-hero-cta-yellow">
                  VER PLANES
                </a>
              </div>
            </div>
          </div>

          <button type="button" className="ld-hero-arrow-desktop prev" onClick={() => goTo(heroSlide - 1)} aria-label="Slide anterior">
            <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="white" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round">
              <polyline points="15 18 9 12 15 6" />
            </svg>
          </button>
          <button type="button" className="ld-hero-arrow-desktop next" onClick={() => goTo(heroSlide + 1)} aria-label="Slide siguiente">
            <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="white" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round">
              <polyline points="9 6 15 12 9 18" />
            </svg>
          </button>

          <div className="ld-hero-dots" role="tablist" aria-label="Slides">
            {HERO_SLIDES.map((s, i) => (
              <button
                key={s.id}
                type="button"
                role="tab"
                aria-label={`Slide ${i + 1}`}
                aria-selected={i === heroSlide}
                onClick={() => goTo(i)}
                className={`ld-hero-dot ${i === heroSlide ? "active" : ""}`}
              />
            ))}
          </div>
        </section>

        {/* ── Benefits ── */}
        <section id="benefits" aria-label="Beneficios" className="ld-benefits">
          <div className="ld-benefits-grid">
            {BENEFITS.map((b, i) => (
              <Reveal key={b.id} delay={i * 100} className="ld-benefit-card">
                <div className="ld-benefit-icon-wrap">
                  <img
                    src={b.icon}
                    alt=""
                    aria-hidden="true"
                    className="ld-benefit-icon"
                    style={{ height: b.id === "speed" ? "80%" : b.id === "network" ? "90%" : "100%" }}
                  />
                </div>
                <h3 className="ld-benefit-title">{b.title}</h3>
                <p className="ld-benefit-desc">{b.desc}</p>
              </Reveal>
            ))}
          </div>
        </section>

        {/* ── Plans ── */}
        <section id="plans" aria-label="Planes" className="ld-plans">
          <Reveal>
            <header className="ld-section-container">
              <h2 className="ld-section-title">ELEGÍ TU VELOCIDAD</h2>
              <p className="ld-section-sub">
                ENCONTRÁ <strong>EL PLAN IDEAL</strong> PARA TU HOGAR
              </p>
            </header>
          </Reveal>

          <div className="ld-plans-grid">
            {plans.map((plan, i) => {
              const isLastSolo = plans.length % 3 === 1 && i === plans.length - 1;
              const speedLabel = plan.download_mbps > 0 ? `${plan.download_mbps} MB` : plan.name;
              return (
                <div key={plan.id} className={isLastSolo ? "ld-plan-featured-col" : ""}>
                  <Reveal delay={i * 120}>
                    <div className="ld-plan-col">
                      <h3 className={`ld-plan-heading ${isLastSolo ? "featured" : ""}`}>
                        {plan.name}
                      </h3>
                      <article className="ld-plan-card">
                        <div>
                          <p className="ld-plan-kicker yellow">VELOCIDAD</p>
                          <p className="ld-plan-new">{speedLabel}</p>
                        </div>
                      </article>
                    </div>
                  </Reveal>
                </div>
              );
            })}
          </div>

          <Reveal delay={180}>
            <div className="ld-plans-cta-wrap">
              <a href={WA_LINK} target="_blank" rel="noopener noreferrer" className="ld-plans-cta">
                CONSULTÁ POR TU PLAN
                <IconWhatsApp size={22} />
              </a>
            </div>
          </Reveal>
        </section>

        {/* ── Wifi ── */}
        <section id="wifi" aria-label="WiFi libre en la ciudad" className="ld-wifi">
          <div className="ld-section-container">
            <Reveal>
              <h2 className="ld-section-title">WIFI LIBRE EN LA CIUDAD</h2>
            </Reveal>
            <Reveal delay={120}>
              <p className="ld-section-sub">
                <strong>CONECTATE GRATIS</strong> EN NUESTROS PUNTOS ESTRATÉGICOS.
              </p>
            </Reveal>
            <Reveal delay={180}>
              <div className="ld-wifi-stage">
                <img src="/img/wifi-neon.png" alt="" aria-hidden="true" className="ld-wifi-img" />
                <div className="ld-wifi-arrows" aria-hidden="true">
                  <img src="/img/flecha-izquierda.png" alt="" />
                  <img src="/img/flecha-derecha.png" alt="" />
                </div>
                <div className="ld-wifi-labels">
                  <h3>ESPACIO<br />VERDE</h3>
                  <h3 style={{ textAlign: "right" }}>PLAZA<br />CENTRAL</h3>
                </div>
              </div>
            </Reveal>
          </div>
        </section>

        {/* ── About ── */}
        <section id="about" aria-label="Somos Connect" className="ld-about">
          <div className="ld-section-container">
            <Reveal>
              <h2 className="ld-section-title">SOMOS CONNECT</h2>
            </Reveal>
            <Reveal delay={100}>
              <p className="ld-about-lead">
                El primer proveedor de fibra óptica en Quitilipi. Desde el inicio apostamos por una{" "}
                <strong>conexión estable, rápida y sin interrupciones,</strong> pensada para acompañar el día a día de cada cliente.
              </p>
            </Reveal>

            <div className="ld-pillars-mobile">
              {PILLARS.map((p, i) => (
                <div key={p.id} style={{ display: "flex", flexDirection: "column", alignItems: "center" }}>
                  {i > 0 ? <div className="ld-pillar-line" aria-hidden="true" /> : null}
                  <Reveal delay={i * 120}>
                    <div style={{ padding: "1.5rem 0" }}>
                      <p className={`ld-pillar-big ${p.isNum ? "num" : ""}`}>{p.big}</p>
                      <p className="ld-pillar-sub">{p.sub}</p>
                    </div>
                  </Reveal>
                </div>
              ))}
            </div>

            <Reveal delay={140}>
              <div className="ld-pillars-desktop">
                {PILLARS.map((p, i) => (
                  <React.Fragment key={p.id}>
                    {i > 0 ? <img src="/img/flecha-morada.png" alt="" aria-hidden="true" style={{ width: 96, height: "auto" }} /> : null}
                    <div>
                      <p className={`ld-pillar-big ${p.isNum ? "num" : ""}`}>{p.big}</p>
                      <p className="ld-pillar-sub">{p.sub}</p>
                    </div>
                  </React.Fragment>
                ))}
              </div>
            </Reveal>

            <Reveal delay={180}>
              <p className="ld-about-closing">
                PORQUE CUANDO EL INTERNET FUNCIONA BIEN, <strong>TODO FUNCIONA MEJOR.</strong>
              </p>
            </Reveal>
          </div>
        </section>

        {/* ── Coverage ── */}
        <section id="coverage" aria-label="Área de cobertura" className="ld-coverage">
          <iframe
            title="Cobertura Connect en Quitilipi"
            loading="lazy"
            referrerPolicy="no-referrer-when-downgrade"
            src="https://www.openstreetmap.org/export/embed.html?bbox=-60.2264%2C-26.8815%2C-60.2124%2C-26.8695&layer=mapnik&marker=-26.875545%2C-60.219452"
            allowFullScreen
          />
        </section>

        {/* ── Contact ── */}
        <section id="contact" aria-label="Contacto" className="ld-contact">
          <div className="ld-section-container">
            <Reveal>
              <h2 className="ld-section-title" style={{ color: "#1a063a" }}>CONTACTANOS</h2>
            </Reveal>
            <Reveal delay={120}>
              <ul className="ld-contact-list">
                <li className="ld-contact-item">
                  <svg viewBox="0 0 24 24" width="64" height="64" fill="none" stroke="#731af1" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                    <path d="M3 9l9-7 9 7v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z" />
                    <polyline points="9 22 9 12 15 12 15 22" />
                  </svg>
                  <p className="ld-contact-label">VISITANOS</p>
                  <p className="ld-contact-val">{CONTACT.address}</p>
                </li>
                <li className="ld-contact-item">
                  <svg viewBox="0 0 24 24" width="64" height="64" fill="none" stroke="#731af1" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                    <path d="M22 16.92v3a2 2 0 0 1-2.18 2 19.79 19.79 0 0 1-8.63-3.07A19.5 19.5 0 0 1 4.69 12a19.79 19.79 0 0 1-3.07-8.67A2 2 0 0 1 3.6 1.27h3a2 2 0 0 1 2 1.72 12.84 12.84 0 0 0 .7 2.81 2 2 0 0 1-.45 2.11L7.91 8.91a16 16 0 0 0 6 6l.91-.91a2 2 0 0 1 2.11-.45 12.84 12.84 0 0 0 2.81.7A2 2 0 0 1 22 16.92z" />
                  </svg>
                  <p className="ld-contact-label">LLAMANOS</p>
                  <a href={`tel:+${CONTACT.phone.replace(/\D/g, "")}`} className="ld-contact-val">{CONTACT.phone}</a>
                </li>
                <li className="ld-contact-item">
                  <svg viewBox="0 0 24 24" width="64" height="64" fill="none" stroke="#731af1" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                    <path d="M4 4h16c1.1 0 2 .9 2 2v12c0 1.1-.9 2-2 2H4c-1.1 0-2-.9-2-2V6c0-1.1.9-2 2-2z" />
                    <polyline points="22,6 12,13 2,6" />
                  </svg>
                  <p className="ld-contact-label">ESCRIBINOS</p>
                  <a href={`mailto:${CONTACT.email}`} className="ld-contact-val">{CONTACT.email}</a>
                </li>
              </ul>
            </Reveal>
          </div>
        </section>

        {/* ── FAQ ── */}
        <section id="faq" aria-label="Preguntas frecuentes" className="ld-faq">
          <div className="ld-section-container">
            <h2 className="ld-section-title">PREGUNTAS FRECUENTES</h2>
            <div className="ld-faq-list">
              {FAQ_ITEMS.map((item) => {
                const isOpen = faqOpenId === item.id;
                return (
                  <div key={item.id} className="ld-faq-row">
                    <button
                      type="button"
                      className="ld-faq-btn"
                      aria-expanded={isOpen}
                      onClick={() => setFaqOpenId(isOpen ? null : item.id)}
                    >
                      {item.question}
                      <span className={`ld-faq-plus ${isOpen ? "open" : ""}`} aria-hidden="true">+</span>
                    </button>
                    <div className={`ld-faq-answer ${isOpen ? "open" : ""}`}>{item.answer}</div>
                  </div>
                );
              })}
            </div>
          </div>
        </section>
      </main>

      {/* ── Footer ── */}
      <footer className="ld-footer" aria-label="Pie de página">
        <div className="ld-footer-inner">
          <div>
            <p className="ld-footer-tagline">
              RÁPIDO. EFICIENTE.<br />SEGURO Y SIN CORTES.
            </p>
            <ul className="ld-footer-contacts">
              <li>{CONTACT.address}</li>
              <li>{CONTACT.phone}</li>
            </ul>
            <div className="ld-socials" aria-label="Redes sociales">
              <a href="https://www.instagram.com/connect.fo/" target="_blank" rel="noopener noreferrer" aria-label="Instagram" className="ld-social-btn">
                <svg viewBox="0 0 24 24" width="26" height="26" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
                  <rect x="2" y="2" width="20" height="20" rx="5" />
                  <circle cx="12" cy="12" r="4" />
                  <circle cx="17.5" cy="6.5" r=".8" fill="currentColor" stroke="none" />
                </svg>
              </a>
              <a href="https://www.facebook.com/connect.fo/" target="_blank" rel="noopener noreferrer" aria-label="Facebook" className="ld-social-btn">
                <svg viewBox="0 0 24 24" width="26" height="26" fill="currentColor">
                  <path d="M18 2h-3a5 5 0 0 0-5 5v3H7v4h3v8h4v-8h3l1-4h-4V7a1 1 0 0 1 1-1h3z" />
                </svg>
              </a>
              <a href={WA_LINK} target="_blank" rel="noopener noreferrer" aria-label="WhatsApp" className="ld-social-btn">
                <IconWhatsApp size={26} />
              </a>
            </div>
          </div>

          <div className="ld-footer-logo-wrap">
            <img src="/img/logo.png" alt="Connect" className="ld-logo" />
          </div>
        </div>
      </footer>

      {/* ── Portal Login Modal ── */}
      <Modal
        opened={loginOpen}
        onClose={() => setLoginOpen(false)}
        centered
        size="sm"
        radius="lg"
        padding="xl"
        withCloseButton
        overlayProps={{ backgroundOpacity: 0.65, blur: 4 }}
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
