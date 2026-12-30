document.addEventListener('DOMContentLoaded', () => {
    const viewer = document.querySelector('[data-carousel-viewer]');
    if (!viewer) return;

    const cards = [...viewer.querySelectorAll('[data-carousel-card]')];
    if (!cards.length) return;

    let carouselIndex = 0;
    const slideIndices = cards.map(() => 0);
    const carouselDotGroups = cards.map((card) => [
        ...card.querySelectorAll('[data-carousel-group-dot]'),
    ]);
    const carouselCounts = [...document.querySelectorAll('[data-carousel-count]')];

    const showSlide = (card, nextIndex) => {
        const cardIndex = cards.indexOf(card);
        const images = [...card.querySelectorAll('[data-carousel-image]')];
        const dots = [...card.querySelectorAll('[data-carousel-dot]')];
        slideIndices[cardIndex] = (nextIndex + images.length) % images.length;
        images.forEach((image, index) => {
            image.hidden = index !== slideIndices[cardIndex];
        });
        dots.forEach((dot, index) => {
            const isCurrent = index === slideIndices[cardIndex];
            dot.classList.toggle('is-current', isCurrent);
            dot.setAttribute('aria-current', String(isCurrent));
        });
    };

    const showCarousel = (nextIndex) => {
        carouselIndex = (nextIndex + cards.length) % cards.length;
        cards.forEach((card, index) => {
            card.hidden = index !== carouselIndex;
        });
        showSlide(cards[carouselIndex], 0);
        carouselDotGroups.forEach((dots) => {
            dots.forEach((dot, index) => {
                const isCurrent = index === carouselIndex;
                dot.classList.toggle('is-current', isCurrent);
                dot.setAttribute('aria-current', String(isCurrent));
            });
        });
        carouselCounts.forEach((count) => {
            count.textContent = `Carrocel ${carouselIndex + 1} de ${cards.length}`;
        });
    };

    const advanceImage = (direction) => {
        const card = cards[carouselIndex];
        const images = card.querySelectorAll('[data-carousel-image]');
        const nextIndex = slideIndices[carouselIndex] + direction;
        showSlide(card, (nextIndex + images.length) % images.length);
    };

    cards.forEach((card, cardIndex) => {
        card.querySelector('[data-carousel-previous]')?.addEventListener('click', () => advanceImage(-1));
        card.querySelector('[data-carousel-next]')?.addEventListener('click', () => advanceImage(1));
        card.querySelectorAll('[data-carousel-dot]').forEach((dot, index) => {
            dot.addEventListener('click', () => showSlide(card, index));
        });

        const feedback = card.querySelector('[data-carousel-feedback]');
        const likeForm = card.querySelector('[data-like-form]');
        likeForm?.addEventListener('submit', async (event) => {
            event.preventDefault();
            const button = likeForm.querySelector('button');
            button.disabled = true;
            try {
                const response = await fetch(card.dataset.likeUrl, {
                    method: 'POST',
                    body: new FormData(likeForm),
                    credentials: 'same-origin',
                });
                const result = await response.json();
                if (!response.ok) throw new Error(result.error || 'Não foi possível atualizar o like.');
                button.classList.toggle('is-liked', result.liked);
                button.setAttribute('aria-pressed', String(result.liked));
                card.querySelector('[data-like-count]').textContent = result.likes;
                feedback.textContent = '';
            } catch (error) {
                feedback.textContent = error.message || 'Falha ao atualizar o like.';
                console.error('Falha ao atualizar like do carrocel:', error);
            } finally {
                button.disabled = false;
            }
        });

        const commentForm = card.querySelector('[data-comment-form]');
        card.querySelector('[data-comment-toggle]')?.addEventListener('click', () => {
            commentForm.hidden = !commentForm.hidden;
            if (!commentForm.hidden) commentForm.querySelector('textarea').focus();
        });
        commentForm?.addEventListener('submit', async (event) => {
            event.preventDefault();
            const submitButton = commentForm.querySelector('button[type="submit"]');
            submitButton.disabled = true;
            try {
                const response = await fetch(card.dataset.commentUrl, {
                    method: 'POST',
                    body: new FormData(commentForm),
                    credentials: 'same-origin',
                });
                const result = await response.json();
                if (!response.ok) throw new Error(result.error || 'Não foi possível incluir o comentário.');

                const comments = card.querySelector('[data-carousel-comments]');
                comments.querySelector('.carousel-no-comments')?.remove();
                const item = document.createElement('li');
                const date = document.createElement('time');
                const name = document.createElement('strong');
                const text = document.createElement('p');
                date.textContent = result.data;
                name.textContent = result.name;
                text.textContent = result.text;
                item.append(date, name, text);
                comments.prepend(item);

                const count = card.querySelector('[data-comment-count]');
                count.textContent = Number(count.textContent) + 1;
                commentForm.reset();
                commentForm.hidden = true;
                feedback.textContent = '';
            } catch (error) {
                feedback.textContent = error.message || 'Falha ao incluir comentário.';
                console.error('Falha ao incluir comentário no carrocel:', error);
            } finally {
                submitButton.disabled = false;
            }
        });

        card.querySelector('[data-carousel-group-previous]')?.addEventListener('click', () => {
            showCarousel(carouselIndex - 1);
        });
        card.querySelector('[data-carousel-group-next]')?.addEventListener('click', () => {
            showCarousel(carouselIndex + 1);
        });
        carouselDotGroups[cardIndex].forEach((dot, index) => {
            dot.addEventListener('click', () => showCarousel(index));
        });
    });

    window.setInterval(() => {
        const card = cards[carouselIndex];
        const images = card.querySelectorAll('[data-carousel-image]');
        if (slideIndices[carouselIndex] === images.length - 1) {
            showCarousel(carouselIndex + 1);
        } else {
            showSlide(card, slideIndices[carouselIndex] + 1);
        }
    }, 4000);
});
