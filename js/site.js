(function () {
  "use strict";

  document.querySelectorAll("[data-carousel]").forEach(function (carousel) {
    var viewport = carousel.querySelector("[data-carousel-viewport]");
    var slides = Array.from(carousel.querySelectorAll(".post-carousel__slide"));
    var previous = carousel.querySelector("[data-carousel-prev]");
    var next = carousel.querySelector("[data-carousel-next]");
    var status = carousel.querySelector("[data-carousel-status]");
    var dots = Array.from(carousel.querySelectorAll("[data-carousel-dot]"));

    if (!viewport || slides.length < 2) {
      return;
    }

    var activeIndex = 0;
    var updateFrame = 0;

    function goTo(index) {
      activeIndex = Math.max(0, Math.min(slides.length - 1, index));
      viewport.scrollTo({
        left: activeIndex * viewport.clientWidth,
        behavior: "smooth"
      });
      updateControls();
    }

    function updateControls() {
      if (previous) previous.disabled = activeIndex === 0;
      if (next) next.disabled = activeIndex === slides.length - 1;
      if (status) status.textContent = "Slide " + (activeIndex + 1) + " of " + slides.length;
      dots.forEach(function (dot, index) {
        if (index === activeIndex) {
          dot.setAttribute("aria-current", "true");
        } else {
          dot.removeAttribute("aria-current");
        }
      });
    }

    if (previous) previous.addEventListener("click", function () { goTo(activeIndex - 1); });
    if (next) next.addEventListener("click", function () { goTo(activeIndex + 1); });
    dots.forEach(function (dot, index) {
      dot.addEventListener("click", function () { goTo(index); });
    });

    viewport.addEventListener("keydown", function (event) {
      if (event.key === "ArrowLeft") {
        event.preventDefault();
        goTo(activeIndex - 1);
      } else if (event.key === "ArrowRight") {
        event.preventDefault();
        goTo(activeIndex + 1);
      }
    });

    viewport.addEventListener("scroll", function () {
      if (updateFrame) cancelAnimationFrame(updateFrame);
      updateFrame = requestAnimationFrame(function () {
        activeIndex = Math.max(0, Math.min(slides.length - 1,
          Math.round(viewport.scrollLeft / viewport.clientWidth)));
        updateControls();
      });
    }, { passive: true });

    updateControls();
  });

  var toggle = document.querySelector(".nav-toggle");
  var nav = document.querySelector(".site-nav");

  if (!toggle || !nav) {
    return;
  }

  toggle.addEventListener("click", function () {
    var open = nav.classList.toggle("is-open");
    toggle.setAttribute("aria-expanded", open ? "true" : "false");
  });

  document.addEventListener("click", function (event) {
    if (!nav.classList.contains("is-open")) {
      return;
    }
    if (nav.contains(event.target) || toggle.contains(event.target)) {
      return;
    }
    nav.classList.remove("is-open");
    toggle.setAttribute("aria-expanded", "false");
  });

  nav.querySelectorAll("a").forEach(function (link) {
    link.addEventListener("click", function () {
      nav.classList.remove("is-open");
      toggle.setAttribute("aria-expanded", "false");
    });
  });
})();
