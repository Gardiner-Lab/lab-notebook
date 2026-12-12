# Runs a chart's script (chart.R, written by app/rplot.py) in the folder given, as it is, and
# keeps what it printed (output.txt) or why it stopped (error.txt). Then, for the page's hover
# values, where each point or bar of the chart landed on the drawing (marks.json): R's SVG has
# no tooltips of its own. The script itself saves the drawing, chart.svg.

folder <- commandArgs(trailingOnly = TRUE)[1]
setwd(folder)
suppressPackageStartupMessages(library(ggplot2))
env <- new.env(parent = globalenv())
said <- character()
failed <- NULL
printed <- capture.output(
  tryCatch(
    withCallingHandlers(
      source("chart.R", local = env, echo = FALSE, print.eval = TRUE, encoding = "UTF-8"),
      warning = function(w) {
        said <<- c(said, paste("Warning:", conditionMessage(w)))
        invokeRestart("muffleWarning")
      },
      message = function(m) {
        said <<- c(said, sub("\n$", "", conditionMessage(m)))
        invokeRestart("muffleMessage")
      }
    ),
    error = function(e) failed <<- conditionMessage(e)
  ),
  type = "output"
)
writeLines(c(printed, said), "output.txt", useBytes = TRUE)
if (!is.null(failed)) {
  writeLines(failed, "error.txt", useBytes = TRUE)
  quit(status = 0)
}

where <- function(p, plotted) {
  svglite::svglite(tempfile(fileext = ".svg"), width = 640 / 72, height = 360 / 72)
  on.exit(grDevices::dev.off())
  print(p)
  grid::grid.force()
  vp <- grep("^panel\\.", grid::grid.ls(viewports = TRUE, grobs = FALSE, print = FALSE)$name, value = TRUE)[1]
  grid::seekViewport(vp)
  loc <- grid::deviceLoc(grid::unit(c(0, 1), "npc"), grid::unit(c(0, 1), "npc"))
  px <- as.numeric(grid::convertX(loc$x, "inches")) * 72
  py <- 360 - as.numeric(grid::convertY(loc$y, "inches")) * 72
  built <- ggplot_build(p)
  pp <- built$layout$panel_params[[1]]
  sx <- function(v) px[1] + (v - pp$x.range[1]) / diff(pp$x.range) * diff(px)
  sy <- function(v) py[1] + (pmax(pmin(v, pp$y.range[2]), pp$y.range[1]) - pp$y.range[1]) / diff(pp$y.range) * diff(py)
  geoms <- vapply(p$layers, function(l) class(l$geom)[1], "")
  xname <- if (is.null(p$labels$x)) "x" else p$labels$x
  show <- function(v) as.character(signif(v, 4))
  tips <- sprintf("%s: %s%s at %s %s (row %s)", plotted$series, show(plotted$y),
                  if (is.null(plotted$err)) "" else ifelse(is.na(plotted$err), "", paste0(" ± ", show(plotted$err))),
                  xname, as.character(plotted$x), plotted$row)
  if (!is.null(plotted$n)) tips <- paste0(tips, ifelse(plotted$n > 1, paste0(", mean of ", plotted$n), ""))
  bar <- match("GeomCol", geoms)
  if (!is.na(bar)) {
    d <- built$data[[bar]]
    key <- paste(as.integer(plotted$series), as.integer(plotted$x))
    at <- match(paste(d$group, round(d$x)), key)
    return(data.frame(kind = "bar", x0 = sx(d$xmin), x1 = sx(d$xmax), y0 = sy(d$ymin), y1 = sy(d$ymax), tip = tips[at]))
  }
  point <- match("GeomPoint", geoms)
  if (is.na(point)) return(NULL)
  d <- built$data[[point]]
  data.frame(kind = "point", x = sx(d$x), y = sy(d$y), tip = tips[seq_len(nrow(d))])
}

marks <- tryCatch(where(env$p, env$plotted), error = function(e) NULL)
title <- if (is.null(env$p$labels$title)) "" else env$p$labels$title
writeLines(jsonlite::toJSON(list(title = title, marks = marks), auto_unbox = TRUE, digits = NA, na = "null"),
           "marks.json", useBytes = TRUE)
