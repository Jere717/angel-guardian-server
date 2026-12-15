/**
 * ÁNGEL GUARDIAN - MOTOR INTERACTIVO DEL MANUAL DE AYUDA Y ADMINISTRACIÓN
 */
document.addEventListener('DOMContentLoaded', () => {
    // --- 1. Cambio de Secciones / Pestañas Módulo ---
    const navItems = document.querySelectorAll('.nav-item');
    const docSections = document.querySelectorAll('.doc-section');
    const tabBtns = document.querySelectorAll('.tab-btn');

    function switchSection(targetId) {
        if (!targetId) return;

        docSections.forEach(section => {
            section.classList.remove('active');
            if (section.id === targetId) {
                section.classList.add('active');
            }
        });

        navItems.forEach(item => {
            item.classList.remove('active');
            if (item.getAttribute('data-target') === targetId) {
                item.classList.add('active');
            }
        });

        tabBtns.forEach(btn => {
            btn.classList.remove('active');
            if (btn.getAttribute('data-target') === targetId) {
                btn.classList.add('active');
            }
        });

        window.scrollTo({ top: 0, behavior: 'smooth' });
    }

    navItems.forEach(item => {
        item.addEventListener('click', (e) => {
            e.preventDefault();
            const target = item.getAttribute('data-target');
            switchSection(target);
            if (history.pushState) {
                history.pushState(null, null, '#' + target);
            }
        });
    });

    tabBtns.forEach(btn => {
        btn.addEventListener('click', () => {
            const target = btn.getAttribute('data-target');
            switchSection(target);
            if (history.pushState) {
                history.pushState(null, null, '#' + target);
            }
        });
    });

    // Cargar pestaña según Hash de URL si existe (ej. #activador)
    const currentHash = window.location.hash.replace('#', '');
    if (currentHash && document.getElementById(currentHash)) {
        switchSection(currentHash);
    }

    // --- 2. Acordeón Interactivo de FAQ y Troubleshooting ---
    const accordionHeaders = document.querySelectorAll('.accordion-header');
    accordionHeaders.forEach(header => {
        header.addEventListener('click', () => {
            const item = header.parentElement;
            item.classList.toggle('active');
        });
    });

    // --- 3. Buscador Instantáneo en Tiempo Real ---
    const searchInput = document.getElementById('searchInput');
    if (searchInput) {
        searchInput.addEventListener('keydown', (e) => {
            if (e.key === 'Enter') {
                e.preventDefault();
                const visibleItem = Array.from(navItems).find(item => item.style.display !== 'none');
                if (visibleItem) {
                    const target = visibleItem.getAttribute('data-target');
                    switchSection(target);
                }
            }
        });
        searchInput.addEventListener('input', (e) => {
            const query = e.target.value.toLowerCase().trim();
            if (!query) {
                navItems.forEach(item => item.style.display = 'flex');
                return;
            }

            navItems.forEach(item => {
                const text = item.textContent.toLowerCase();
                const targetId = item.getAttribute('data-target');
                const targetEl = document.getElementById(targetId);
                const sectionText = targetEl ? targetEl.textContent.toLowerCase() : '';

                if (text.includes(query) || sectionText.includes(query)) {
                    item.style.display = 'flex';
                } else {
                    item.style.display = 'none';
                }
            });
        });
    }
});
