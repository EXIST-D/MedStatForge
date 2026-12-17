# Run with the same Rscript and library path as the statistics Worker.
root <- Sys.getenv("MEDICAL_SKILL_ROOT", "integrations/medical-analysis-skill")
paths <- Sys.glob(file.path(root, "modules", "*", "module.yml"))
stopifnot(length(paths) > 0)
base_packages <- c("yaml", "jsonlite", "digest", "openxlsx2", "ggplot2", "patchwork",
                   "svglite", "png", "qgraph", "renv", "ragg")
for (pkg in base_packages) {
  if (!requireNamespace(pkg, quietly = TRUE)) stop("Unavailable: ", pkg)
}
checked <- character()
for (path in paths) {
  spec <- yaml::read_yaml(path)
  stopifnot(file.exists(file.path(dirname(path), spec$entrypoint)))
  for (dep in spec$required_packages) {
    if (!requireNamespace(dep$name, quietly = TRUE) ||
        packageVersion(dep$name) < package_version(dep$minimum_version)) {
      stop(spec$id, " requires ", dep$name, " >= ", dep$minimum_version)
    }
    checked <- union(checked, dep$name)
  }
}
packages <- sort(union(checked, base_packages))
cat(R.version.string, "\n")
for (pkg in packages) cat(pkg, as.character(packageVersion(pkg)), "\n")
cat(length(paths), "modules,", length(packages), "distinct packages verified\n")
