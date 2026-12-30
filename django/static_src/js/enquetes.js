(() => {
    const modal = document.querySelector('[data-enquete-modal]');
    if (!modal) {
        return;
    }

    const title = modal.querySelector('[data-enquete-title]');
    const description = modal.querySelector('[data-enquete-description]');
    const chart = modal.querySelector('[data-enquete-chart]');
    const legend = modal.querySelector('[data-enquete-legend]');
    const error = modal.querySelector('[data-enquete-error]');
    const percentageNote = modal.querySelector('[data-enquete-percentage-note]');
    const colors = ['#4472c4', '#ed7d31', '#70ad47', '#a5a5a5', '#ffc000', '#5b9bd5'];

    const clear = element => {
        while (element.firstChild) {
            element.removeChild(element.firstChild);
        }
    };

    const resultItems = data => [
        ...data.opcoes,
        {opcao: 'Voto em branco', votos: data.votos_em_branco},
    ];

    const getPercentage = (count, totalVoters) => (
        totalVoters ? (count / totalVoters) * 100 : 0
    );

    const formatPercentage = percentage => (
        `${new Intl.NumberFormat('pt-BR', {maximumFractionDigits: 1}).format(percentage)}%`
    );

    const renderLegend = (items, totalVoters) => {
        clear(legend);
        items.forEach((item, index) => {
            const row = document.createElement('div');
            row.className = 'enquete-legend-item';
            const swatch = document.createElement('span');
            swatch.className = 'enquete-legend-swatch';
            swatch.style.backgroundColor = colors[index % colors.length];
            const label = document.createElement('span');
            const percentage = formatPercentage(getPercentage(item.votos, totalVoters));
            label.textContent = `${item.opcao}: ${item.votos} (${percentage})`;
            row.append(swatch, label);
            legend.append(row);
        });
    };

    const renderBars = (items, totalVoters) => {
        clear(chart);
        items.forEach((item, index) => {
            const row = document.createElement('div');
            row.className = 'enquete-bar-row';
            const label = document.createElement('span');
            label.textContent = item.opcao;
            const track = document.createElement('div');
            track.className = 'enquete-bar-track';
            const bar = document.createElement('div');
            bar.className = 'enquete-bar';
            const percentageValue = getPercentage(item.votos, totalVoters);
            bar.style.width = `${Math.min(percentageValue, 100)}%`;
            bar.style.backgroundColor = colors[index % colors.length];
            const count = document.createElement('strong');
            count.textContent = `${item.votos} (${formatPercentage(percentageValue)})`;
            track.append(bar);
            row.append(label, track, count);
            chart.append(row);
        });
    };

    const renderPie = (items, totalVoters) => {
        clear(chart);
        const pie = document.createElement('div');
        pie.className = 'enquete-pie';
        if (totalVoters) {
            let end = 0;
            const segments = items.map((item, index) => {
                const start = end;
                end += (item.votos / totalVoters) * 360;
                return `${colors[index % colors.length]} ${start}deg ${end}deg`;
            });
            pie.style.background = `conic-gradient(${segments.join(', ')})`;
        }
        chart.append(pie);
    };

    const showResults = async url => {
        modal.hidden = false;
        title.textContent = 'Resultado';
        description.textContent = '';
        error.textContent = '';
        percentageNote.textContent = '';
        clear(chart);
        clear(legend);
        try {
            const response = await fetch(url, {
                headers: {'X-Requested-With': 'XMLHttpRequest'},
                credentials: 'same-origin',
            });
            if (!response.ok) {
                throw new Error(`Não foi possível carregar o resultado (${response.status}).`);
            }
            const data = await response.json();
            const items = resultItems(data);
            const totalVoters = Number(data.total_votantes) || 0;
            title.textContent = data.titulo;
            description.textContent = data.descricao;
            percentageNote.textContent = data.multiplas_respostas
                ? 'Percentuais sobre o total de votantes; podem somar mais de 100% em votação múltipla.'
                : 'Percentuais sobre o total de votantes, incluindo votos em branco.';
            renderLegend(items, totalVoters);
            if (data.multiplas_respostas) {
                renderBars(items, totalVoters);
            } else {
                renderPie(items, totalVoters);
            }
        } catch (exception) {
            error.textContent = exception.message || 'Não foi possível carregar o resultado.';
        }
    };

    document.addEventListener('click', event => {
        const resultsButton = event.target.closest('[data-enquete-results]');
        if (resultsButton && !resultsButton.disabled) {
            showResults(resultsButton.dataset.enqueteResults);
        }
        if (event.target.closest('[data-enquete-close]') || event.target === modal) {
            modal.hidden = true;
        }
    });

    document.addEventListener('keydown', event => {
        if (event.key === 'Escape' && !modal.hidden) {
            modal.hidden = true;
        }
    });
})();
